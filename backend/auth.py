"""OIDC relying-party auth, sessions, and decorators."""

from __future__ import annotations

import secrets
from functools import wraps
from typing import Optional
from urllib.parse import urlencode

import jwt
import requests
from flask import Blueprint, abort, jsonify, redirect, request, session, url_for

from .adapters.airtable import tools_table_url
from .booked_sync import (
    next_sync_at,
    push_enabled,
    reservation_url_template,
    sync_enabled,
    sync_interval_seconds,
)
from .config import as_bool, as_csv, get_config

bp = Blueprint("auth", __name__)

DISCOVERY_FIELDS = {
    "authorization_endpoint": str,
    "token_endpoint": str,
    "jwks_uri": str,
    "issuer": str,
}


DEFAULT_LOGOUT_REDIRECT = "http://protohaven.org"


def dev_mode() -> bool:
    return as_bool(get_config("auth/dev_mode"), default=False)


def oidc_enabled() -> bool:
    return bool(get_config("oidc/issuer") and get_config("oidc/client_id"))


def login_configured() -> bool:
    """Return whether visitors can be sent straight to the OIDC provider."""
    return oidc_enabled() and not dev_mode()


def logout_redirect_url() -> str:
    """Return the URL browsers land on after signing out."""
    configured = str(get_config("auth/logout_redirect_url") or "").strip()
    return configured or DEFAULT_LOGOUT_REDIRECT


def _discovery() -> dict[str, str]:
    issuer = str(get_config("oidc/issuer", "")).rstrip("/")
    if not issuer:
        raise RuntimeError("oidc/issuer is not configured")
    if not hasattr(bp, "_discovery_cache"):
        setattr(bp, "_discovery_cache", {})
    cache = getattr(bp, "_discovery_cache")
    if issuer in cache:
        return cache[issuer]
    url = f"{issuer}/.well-known/openid-configuration"
    resp = requests.get(url, timeout=5)
    resp.raise_for_status()
    data = resp.json()
    out = {key: data[key] for key in DISCOVERY_FIELDS}
    cache[issuer] = out
    return out


def _redirect_uri() -> str:
    configured = get_config("oidc/redirect_uri")
    if configured:
        return str(configured)
    return url_for("auth.callback", _external=True)


def _jwt_client():
    discovery = _discovery()
    return jwt.PyJWKClient(discovery["jwks_uri"], cache_keys=True)


def session_user_from_claims(claims: dict) -> dict:
    email = claims.get("email") or f"{claims.get('sub', 'unknown')}@oidc.local"
    sub = str(claims.get("sub") or claims.get("neon_id") or f"dev:{email}")
    name = claims.get("name") or email.split("@", maxsplit=1)[0]
    parts = name.split(" ", 1)
    roles = list(claims.get("roles") or [])
    return {
        "id": sub,
        "sub": sub,
        "neonId": sub,
        "email": email,
        "emailAddress": email,
        "name": name,
        "firstName": parts[0],
        "lastName": parts[1] if len(parts) > 1 else "",
        "roles": roles,
        "clearances": list(claims.get("clearances") or []),
        "member": bool(claims.get("member", True)),
        "isAdmin": _roles_are_admin(roles),
    }


def _roles_are_admin(roles: list[str]) -> bool:
    wanted = set(as_csv(get_config("auth/admin_roles")))
    api_role = str(get_config("auth/api_server_role") or "")
    if api_role:
        wanted.add(api_role)
    return bool(wanted.intersection({str(r) for r in roles}))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "authentication required"}), 401
            return redirect("/auth/login")
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = session.get("user")
        if not user or not user.get("isAdmin"):
            if request.path.startswith("/api/"):
                return jsonify({"error": "admin privileges required"}), 403
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def current_user():
    return session.get("user")


@bp.get("/api/me")
@login_required
def me():
    user = current_user()
    return jsonify({"user": user, "admin": bool(user and user.get("isAdmin"))})


def booked_reservation_url() -> Optional[str]:
    """Link template for synced reservations, or None when Booked is unconfigured."""
    try:
        return reservation_url_template()
    except RuntimeError:
        # The modal shows the Booked reference without a link rather than the
        # whole config request failing on a deployment without Booked.
        return None


@bp.get("/api/config")
def client_config():
    dev_mode_enabled = dev_mode()
    return jsonify(
        {
            "appName": get_config("app/name", "Protohaven Reservations"),
            "oidcEnabled": oidc_enabled() and not dev_mode_enabled,
            "devMode": dev_mode_enabled,
            "loggedIn": bool(session.get("user")),
            "resourceAdminUrl": tools_table_url(),
            "bookedReservationUrl": booked_reservation_url(),
            "bookedSync": {
                "enabled": sync_enabled(),
                "pushEnabled": push_enabled(),
                "intervalSeconds": sync_interval_seconds(),
                "nextSyncAt": next_sync_at(),
            },
            "businessHours": {
                "start": int(get_config("reservations/business_hours/start", 10)),
                "end": int(get_config("reservations/business_hours/end", 22)),
            },
        }
    )


@bp.get("/auth/login")
def login():
    if not oidc_enabled():
        if dev_mode():
            return redirect("/?login=dev")
        return (
            "OIDC is not configured (set oidc/issuer, oidc/client_id, oidc/client_secret)",
            503,
        )
    if dev_mode():
        return redirect("/?login=dev")
    discovery = _discovery()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    session["oidc_state"] = state
    session["oidc_nonce"] = nonce
    params = {
        "client_id": get_config("oidc/client_id"),
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": get_config("oidc/scopes", "openid profile email"),
        "state": state,
        "nonce": nonce,
    }
    return redirect(f"{discovery['authorization_endpoint']}?{urlencode(params)}")


@bp.get("/auth/callback")
def callback():
    if request.args.get("error"):
        return (
            f"OIDC error: {request.args.get('error')} "
            f"{request.args.get('error_description', '')}",
            400,
        )
    state = request.args.get("state")
    expected_state = session.pop("oidc_state", None)
    if (
        not state
        or not expected_state
        or not secrets.compare_digest(state, expected_state)
    ):
        return "Invalid OIDC state", 400
    code = request.args.get("code")
    if not code:
        return "Missing OIDC authorization code", 400

    discovery = _discovery()
    token_resp = requests.post(
        discovery["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": _redirect_uri(),
            "client_id": get_config("oidc/client_id"),
            "client_secret": get_config("oidc/client_secret", ""),
        },
        timeout=10,
    )
    if token_resp.status_code != 200:
        return f"OIDC token exchange failed: {token_resp.text}", 400
    tokens = token_resp.json()
    id_token = tokens.get("id_token")
    if not id_token:
        return "OIDC token response did not include an id_token", 400

    client_id = str(get_config("oidc/client_id"))
    try:
        signing_key = _jwt_client().get_signing_key_from_jwt(id_token)
        payload = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=discovery["issuer"],
            options={"verify_aud": True, "verify_iss": True},
        )
    except jwt.PyJWTError as exc:
        return f"OIDC token validation failed: {exc}", 400

    expected_nonce = session.pop("oidc_nonce", None)
    if expected_nonce and payload.get("nonce") != expected_nonce:
        return "OIDC nonce mismatch", 400

    session.clear()
    session["user"] = session_user_from_claims(payload)
    return redirect("/")


@bp.post("/auth/dev-login")
def dev_login():
    if not dev_mode():
        abort(404)
    data = request.get_json(silent=True) or request.form
    email = str(data.get("email") or "").strip()
    name = str(data.get("name") or email.split("@", maxsplit=1)[0]).strip()
    if not email:
        return jsonify({"error": "email is required"}), 400
    roles = as_csv(data.get("roles") or get_config("auth/dev_roles"))
    admin_roles = set(as_csv(get_config("auth/admin_roles")))
    api_role = str(get_config("auth/api_server_role") or "")
    if api_role:
        admin_roles.add(api_role)
    is_admin = bool(admin_roles.intersection(roles))
    claims = {
        "sub": f"dev:{email}",
        "email": email,
        "name": name,
        "roles": roles,
        "clearances": [],
        "member": True,
    }
    if is_admin:
        claims["roles"] = list(set(roles) | {api_role or "Admin"})
    session.clear()
    session["user"] = session_user_from_claims(claims)
    return jsonify({"ok": True, "userId": session["user"]["id"]})


@bp.post("/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True, "redirect": logout_redirect_url()})
