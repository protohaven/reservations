"""Flask application factory."""

from __future__ import annotations

import logging
import os

from flask import Flask, jsonify, redirect, send_from_directory, session

from . import api, auth, booked_api
from .config import as_bool, get_config
from .db import close_db, init_db
from .scheduler import refresh_resources

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")

# The Svelte app is a single hash-routed page at "/". Anything else that is not
# a real file in the build output is a 404 -- never index.html. Returning HTML
# for missing assets or unknown paths made browsers report a blocked module
# ("disallowed MIME type text/html") instead of a plain 404.
SPA_PATHS = frozenset({"", "index.html"})


def create_app() -> Flask:
    app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
    app.secret_key = get_config("app/secret_key") or "dev-secret-change-me"
    app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False

    logging.basicConfig(
        level=getattr(
            logging, str(get_config("general/log_level", "INFO")).upper(), logging.INFO
        ),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    init_db()
    app.teardown_appcontext(close_db)

    try:
        changes = refresh_resources()
        if changes:
            logging.getLogger(__name__).info(
                "Resource cache loaded (%d changes)", len(changes)
            )
    except Exception:  # pragma: no cover - resource source is optional at startup
        logging.getLogger(__name__).exception("Initial resource cache load failed")

    app.register_blueprint(auth.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(booked_api.bp)

    @app.after_request
    def add_cors_headers(response):
        origins = get_config("server/cors_origins")
        if origins and as_bool(get_config("server/cors_enabled"), default=False):
            response.headers.setdefault("Access-Control-Allow-Origin", str(origins))
            response.headers.setdefault("Access-Control-Allow-Credentials", "true")
            response.headers.setdefault(
                "Access-Control-Allow-Headers",
                "Content-Type, X-Booked-ApiId, X-Booked-ApiKey, Authorization",
            )
            response.headers.setdefault(
                "Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            )
        return response

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"})

    # Serve the built Svelte frontend (SPA fallback).
    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def spa(path: str):
        if path.startswith(
            ("api/", "auth/", "Resources", "Reservations", "Users", "Groups")
        ):
            return jsonify({"error": "not found"}), 404
        # In production the app has no landing page: anonymous visitors go
        # straight to the OIDC provider instead of a "Sign in" button.
        if path in SPA_PATHS and not session.get("user") and auth.login_configured():
            return redirect("/auth/login")
        full_path = os.path.join(STATIC_DIR, path) if path else ""
        if path and os.path.isfile(full_path):
            return send_from_directory(STATIC_DIR, path)
        if path not in SPA_PATHS:
            return jsonify({"error": "not found", "path": f"/{path}"}), 404
        index = os.path.join(STATIC_DIR, "index.html")
        if os.path.isfile(index):
            return send_from_directory(STATIC_DIR, "index.html")
        return jsonify({"app": get_config("app/name"), "status": "ok"})

    return app
