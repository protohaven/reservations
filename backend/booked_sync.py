"""Poll an external Booked Scheduler API and mirror its reservations locally.

This is used when the reservation system runs alongside a legacy Booked
instance: reservations created in Booked are imported into the local SQLite
store so they appear in the local UI and APIs.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin

import requests

from .config import as_bool, get_config
from .db import (
    delete_stale_booked_reservations,
    parse_dt,
    upsert_booked_reservation,
)
from .resource_cache import cache as resource_cache

UTC = timezone.utc
log = logging.getLogger("booked_sync")

# Booked reservation payloads usually carry only a userId, so the owner's name
# is looked up from Booked's user list. The map is cached between sync runs;
# refreshing it is best-effort so a missing permission never breaks the sync.
USER_REFRESH_SECONDS = 6 * 60 * 60
_user_cache: dict[str, Any] = {"names": {}, "refreshed_at": None}


def sync_enabled() -> bool:
    """Return whether polling from an external Booked API is configured."""
    return as_bool(get_config("booked/sync/enabled"), default=False) and bool(
        sync_base_url()
    )


def sync_base_url() -> str:
    return str(get_config("booked/sync/base_url") or "").strip()


def sync_interval_seconds() -> int:
    return int(get_config("booked/sync/interval_seconds", 1800))


def sync_jitter_seconds() -> int:
    return max(0, int(get_config("booked/sync/jitter_seconds", 120)))


def _headers() -> dict[str, str]:
    return {
        "X-Booked-ApiId": str(get_config("booked/id") or ""),
        "X-Booked-ApiKey": str(get_config("booked/key") or ""),
        "Accept": "application/json",
    }


def _reservations_url() -> str:
    base = sync_base_url()
    if not base:
        raise RuntimeError("booked/sync/base_url is not configured")
    return urljoin(base.rstrip("/") + "/", "Reservations/")


def fetch_booked_reservations(
    window_start: datetime, window_end: datetime
) -> list[dict[str, Any]]:
    """Fetch reservations from the configured Booked API for a time window."""
    params = {
        "startDateTime": window_start.astimezone(UTC).isoformat(),
        "endDateTime": window_end.astimezone(UTC).isoformat(),
    }
    url = _reservations_url()
    resp = requests.get(
        url,
        headers=_headers(),
        params=params,
        timeout=30,
    )
    if resp.status_code == 404:
        raise RuntimeError(
            f"Booked API returned 404 for {url}; check booked/sync/base_url "
            "(Booked's REST API lives under /Web/Services/)"
        )
    resp.raise_for_status()
    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError(
            f"Booked API did not return JSON from {url}: "
            f"{resp.text.strip()[:200]!r}; check booked/sync/base_url"
        ) from exc
    raw = payload.get("reservations") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise RuntimeError("Booked API response did not include a reservations list")

    # Some Booked deployments return reservations outside the requested range.
    filtered: list[dict[str, Any]] = []
    for item in raw:
        try:
            start = parse_dt(item.get("startDate") or item.get("startDateTime"))
        except (TypeError, ValueError):
            continue
        if start and window_start <= start <= window_end:
            filtered.append(item)
    return filtered


def _users_url() -> str:
    base = sync_base_url()
    if not base:
        raise RuntimeError("booked/sync/base_url is not configured")
    return urljoin(base.rstrip("/") + "/", "Users/")


def fetch_booked_users() -> list[dict[str, Any]]:
    """Fetch every user from the configured Booked API."""
    url = _users_url()
    resp = requests.get(url, headers=_headers(), timeout=30)
    resp.raise_for_status()
    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"Booked API did not return JSON from {url}") from exc
    raw = payload.get("users") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        raise RuntimeError("Booked API response did not include a users list")
    return raw


def _full_name(user: dict[str, Any]) -> str:
    """Join a Booked user's first and last name, or "" when both are blank."""
    return " ".join(
        part
        for part in (
            str(user.get("firstName") or "").strip(),
            str(user.get("lastName") or "").strip(),
        )
        if part
    )


def _display_name(user: dict[str, Any]) -> str:
    """Best human-readable name for a Booked user record."""
    full = _full_name(user)
    if full:
        return full
    for key in ("userName", "username", "name", "emailAddress", "email"):
        value = str(user.get(key) or "").strip()
        if value:
            # A bare email address reads better as its local part.
            return value.split("@", 1)[0] if "@" in value else value
    return ""


def refresh_user_names(force: bool = False) -> dict[str, str]:
    """Refresh the Booked user id -> name map, keeping stale names on failure."""
    now = datetime.now(UTC)
    refreshed_at = _user_cache["refreshed_at"]
    if (
        not force
        and _user_cache["names"]
        and refreshed_at
        and (now - refreshed_at).total_seconds() < USER_REFRESH_SECONDS
    ):
        return _user_cache["names"]
    try:
        users = fetch_booked_users()
    except Exception as exc:  # pylint: disable=broad-except
        log.warning("Could not refresh Booked user names: %s", exc)
        return _user_cache["names"]
    names: dict[str, str] = {}
    for user in users:
        if not isinstance(user, dict):
            continue
        user_id = str(user.get("id") or user.get("userId") or "").strip()
        name = _display_name(user)
        if user_id and name:
            names[user_id] = name
    _user_cache["names"] = names
    _user_cache["refreshed_at"] = now
    return names


def _attr_value(attrs: Any, attr_id: int) -> str:
    if not isinstance(attrs, list):
        return ""
    for attr in attrs:
        if not isinstance(attr, dict):
            continue
        raw_id = attr.get("id", attr.get("attributeId"))
        if raw_id is None or str(raw_id) != str(attr_id):
            continue
        value = attr.get("value", attr.get("attributeValue", ""))
        return str(value or "")
    return ""


def normalize_reservation(data: dict[str, Any]) -> dict[str, Any] | None:
    """Convert a Booked reservation payload into local upsert fields."""
    reference = str(
        data.get("referenceNumber") or data.get("reference_number") or ""
    ).strip()
    if not reference:
        return None

    start = parse_dt(data.get("startDate") or data.get("startDateTime"))
    end = parse_dt(data.get("endDate") or data.get("endDateTime"))
    if not start or not end or end <= start:
        return None

    nested_resource = data.get("resource")
    nested_resource = nested_resource if isinstance(nested_resource, dict) else {}
    raw_resource_id = (
        data.get("resourceId")
        or nested_resource.get("resourceId")
        or nested_resource.get("id")
    )
    resource_id = 0
    if raw_resource_id not in (None, ""):
        try:
            resource_id = int(raw_resource_id)
        except (TypeError, ValueError):
            resource_id = 0

    cached = resource_cache.get_resource(resource_id) if resource_id else None
    resource = {**(cached or {}), **nested_resource}
    attrs = (
        resource.get("customAttributes")
        or data.get("customAttributes")
        or data.get("resourceCustomAttributes")
        or []
    )
    area_attr = int(get_config("booked/resource_custom_attribute/area", 2))
    code_attr = int(get_config("booked/resource_custom_attribute/tool_code", 3))
    area = str(
        resource.get("area")
        or data.get("resourceArea")
        or _attr_value(attrs, area_attr)
        or ""
    )
    tool_code = str(
        resource.get("toolCode")
        or data.get("resourceToolCode")
        or _attr_value(attrs, code_attr)
        or ""
    )
    resource_name = str(
        resource.get("name")
        or data.get("resourceName")
        or (f"Resource {resource_id}" if resource_id else "Unknown resource")
    )

    user = data.get("user")
    user = user if isinstance(user, dict) else {}
    user_id = (
        data.get("userId")
        or data.get("userid")
        or user.get("id")
        or user.get("userId")
        or user.get("sub")
        or ""
    )
    email = (
        data.get("userEmail")
        or data.get("emailAddress")
        or user.get("email")
        or user.get("emailAddress")
        or ""
    )
    name = (
        data.get("userName")
        or user.get("name")
        or _full_name(user)
        or _user_cache["names"].get(str(user_id), "")
        or (str(email).split("@", 1)[0] if email else "")
        or f"User {user_id}"
    )
    roles = data.get("userRoles") or user.get("roles") or []

    return {
        "referenceNumber": reference,
        "userId": str(user_id),
        "userEmail": str(email),
        "userName": str(name),
        "userRoles": list(roles) if isinstance(roles, list) else [],
        "resourceId": resource_id,
        "resourceName": resource_name,
        "resourceArea": area,
        "resourceToolCode": tool_code,
        "resourceColor": resource.get("color") or data.get("resourceColor"),
        "resourceCustomAttributes": attrs if isinstance(attrs, list) else [],
        "title": str(data.get("title") or "Reservation"),
        "description": str(data.get("description") or ""),
        "startDateTime": start.isoformat(),
        "endDateTime": end.isoformat(),
    }


def sync_reservations(now: datetime | None = None) -> dict[str, Any]:
    """Fetch Booked reservations and mirror them into the local database."""
    if not sync_enabled():
        return {
            "enabled": False,
            "fetched": 0,
            "upserted": 0,
            "skipped": 0,
            "deleted": 0,
        }
    now = now or datetime.now(UTC)
    lookback_days = float(get_config("booked/sync/lookback_days", 30))
    lookahead_days = float(get_config("booked/sync/lookahead_days", 180))
    window_start = now - timedelta(days=lookback_days)
    window_end = now + timedelta(days=lookahead_days)

    fetched = fetch_booked_reservations(window_start, window_end)
    # Imported bookings often carry only an owner id; resolve those to names
    # from Booked's user list so the UI never has to show "User 81".
    if any(not (item.get("userName") or item.get("userEmail")) for item in fetched):
        refresh_user_names()
    keep: set[str] = set()
    upserted = 0
    skipped = 0
    for item in fetched:
        try:
            record = normalize_reservation(item)
        except (TypeError, ValueError):
            record = None
        if not record:
            skipped += 1
            continue
        upsert_booked_reservation(record)
        keep.add(record["referenceNumber"])
        upserted += 1

    deleted = delete_stale_booked_reservations(window_start, window_end, keep)
    log.info(
        "Booked reservation sync complete: fetched=%d upserted=%d skipped=%d deleted=%d",
        len(fetched),
        upserted,
        skipped,
        deleted,
    )
    return {
        "enabled": True,
        "fetched": len(fetched),
        "upserted": upserted,
        "skipped": skipped,
        "deleted": deleted,
    }
