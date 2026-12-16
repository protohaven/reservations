"""In-process reminder scheduler."""

from __future__ import annotations

import logging
import threading
import time

from flask import Flask

from .notifications import send_reminders

log = logging.getLogger(__name__)


def start_scheduler(app: Flask, interval_seconds: int = 60) -> None:
    if app.config.get("SCHEDULER_STARTED"):
        return
    app.config["SCHEDULER_STARTED"] = True

    def loop() -> None:
        while True:
            try:
                sent = send_reminders()
                if sent:
                    log.info("Sent %d reservation reminder(s)", sent)
            except Exception:  # pragma: no cover - defensive background loop
                log.exception("Reservation reminder sweep failed")
            time.sleep(interval_seconds)

    thread = threading.Thread(target=loop, name="reservation-reminders", daemon=True)
    thread.start()
    log.info("Reservation reminder scheduler started")
