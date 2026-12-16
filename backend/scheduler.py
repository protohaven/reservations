"""In-process reminder and resource-cache scheduler."""

from __future__ import annotations

import logging
import threading
import time

from flask import Flask

from .adapters.airtable import db_mode, sync_resources
from .config import as_bool, get_config
from .notifications import send_reminders

log = logging.getLogger(__name__)


def refresh_resources() -> list[str]:
    """Load tools/areas from NocoDB or Airtable into the resource cache."""
    mode = db_mode()
    if mode == "airtable":
        if not as_bool(get_config("airtable/enabled"), default=False) or not get_config(
            "airtable/token"
        ):
            return []
    elif mode == "nocodb":
        if not get_config("nocodb/requests/url") or not get_config(
            "nocodb/requests/token"
        ):
            return []
    else:
        raise RuntimeError(f"Unsupported resource database mode: {mode}")
    return sync_resources()


def start_scheduler(app: Flask, interval_seconds: int = 60) -> None:
    if app.config.get("SCHEDULER_STARTED"):
        return
    app.config["SCHEDULER_STARTED"] = True
    resource_refresh_seconds = int(get_config("general/resource_refresh_seconds", 300))
    last_resource_refresh = 0.0

    def loop() -> None:
        nonlocal last_resource_refresh
        while True:
            try:
                sent = send_reminders()
                if sent:
                    log.info("Sent %d reservation reminder(s)", sent)
            except Exception:  # pragma: no cover - defensive background loop
                log.exception("Reservation reminder sweep failed")
            try:
                now = time.monotonic()
                if now - last_resource_refresh >= resource_refresh_seconds:
                    changes = refresh_resources()
                    if changes:
                        log.info(
                            "Resource cache refreshed (%d changes)",
                            len(changes),
                        )
                    last_resource_refresh = now
            except Exception:  # pragma: no cover - defensive background loop
                log.exception("Resource cache refresh failed")
            time.sleep(interval_seconds)

    thread = threading.Thread(target=loop, name="reservation-scheduler", daemon=True)
    thread.start()
    log.info("Reservation scheduler started")
