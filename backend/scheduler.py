"""In-process reminder and resource-cache scheduler."""

from __future__ import annotations

import logging
import random
import threading
import time

from flask import Flask

from .adapters.airtable import db_mode, sync_resources
from .booked_sync import set_next_sync_at
from .booked_sync import sync_enabled as booked_sync_enabled
from .booked_sync import sync_interval_seconds as booked_sync_interval_seconds
from .booked_sync import sync_jitter_seconds as booked_sync_jitter_seconds
from .booked_sync import sync_reservations as sync_booked_reservations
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
    booked_interval = booked_sync_interval_seconds()
    booked_jitter = booked_sync_jitter_seconds()

    next_booked_sync = 0.0

    def plan_next_booked_sync(delay: float) -> None:
        # Keep the monotonic clock for the loop and the wall clock for the app,
        # which reports the wait until the next poll to the browser.
        nonlocal next_booked_sync
        next_booked_sync = time.monotonic() + delay
        set_next_sync_at(time.time() + delay if booked_sync_enabled() else None)

    plan_next_booked_sync(random.uniform(0, booked_jitter))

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
                if booked_sync_enabled() and now >= next_booked_sync:
                    result = sync_booked_reservations()
                    log.info(
                        "Booked reservation sync: fetched=%d upserted=%d "
                        "deleted=%d pushed=%d",
                        result.get("fetched", 0),
                        result.get("upserted", 0),
                        result.get("deleted", 0),
                        result.get("pushed", 0),
                    )
                    plan_next_booked_sync(
                        booked_interval + random.uniform(0, booked_jitter)
                    )
            except Exception:  # pragma: no cover - defensive background loop
                log.exception("Booked reservation sync failed")
                plan_next_booked_sync(
                    booked_interval + random.uniform(0, booked_jitter)
                )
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
