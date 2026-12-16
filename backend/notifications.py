"""Email reminders and cancellation notifications."""

from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from .config import as_bool, as_csv, get_config
from .db import list_upcoming_reservations, mark_reminder_sent, parse_dt

log = logging.getLogger(__name__)
UTC = timezone.utc


def _fmt_time(value: str | None) -> str:
    return value or "(unknown)"


def send_email(to: str, subject: str, body: str) -> bool:
    to = to.strip()
    if not to:
        return False
    backend = str(get_config("email/backend", "console")).lower()
    if backend == "smtp":
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = get_config("email/from", "reservations@protohaven.org")
        msg["To"] = to
        msg.set_content(body)
        host = get_config("email/smtp_host")
        port = int(get_config("email/smtp_port", 587))
        user = get_config("email/smtp_user")
        password = get_config("email/smtp_password")
        use_tls = as_bool(get_config("email/smtp_tls"), default=True)
        with smtplib.SMTP(host, port, timeout=15) as smtp:
            if use_tls:
                smtp.starttls()
            if user:
                smtp.login(user, password or "")
            smtp.send_message(msg)
        log.info("Sent email '%s' to %s", subject, to)
        return True
    # console/logging backend
    log.info("EMAIL to=%s subject=%s body=%s", to, subject, body)
    return True


def reminder_body(reservation: dict, resource: dict) -> str:
    user_name = reservation.get("userName") or reservation.get("userEmail") or "there"
    return (
        f"Hi {user_name},\n\n"
        f"This is a reminder that you have an upcoming reservation:\n\n"
        f"  Resource: {resource.get('name')} ({resource.get('area') or 'no area'})\n"
        f"  Start:    {_fmt_time(reservation.get('startDate'))}\n"
        f"  End:      {_fmt_time(reservation.get('endDate'))}\n"
        f"  Title:    {reservation.get('title')}\n\n"
        f"Reference: {reservation.get('referenceNumber')}\n"
    )


def cancellation_body(reservation: dict, resource: dict, actor_name: str) -> str:
    user_name = reservation.get("userName") or reservation.get("userEmail") or "there"
    return (
        f"Hi {user_name},\n\n"
        f"A reservation was cancelled by {actor_name}:\n\n"
        f"  Resource: {resource.get('name')}\n"
        f"  Start:    {_fmt_time(reservation.get('startDate'))}\n"
        f"  End:      {_fmt_time(reservation.get('endDate'))}\n"
        f"  Title:    {reservation.get('title')}\n\n"
        f"Reference: {reservation.get('referenceNumber')}\n"
    )


def notify_cancellation(reservation: dict, actor: dict | None = None) -> None:
    if not as_bool(get_config("email/cancellation_email/enabled"), default=False):
        return
    actor_name = "a system process"
    if actor:
        actor_name = actor.get("email") or actor.get("firstName") or "an administrator"
    resource = reservation.get("resource") or {}
    send_email(
        reservation.get("userEmail", ""),
        f"Reservation cancelled: {resource.get('name', 'resource')}",
        cancellation_body(reservation, resource, actor_name),
    )
    if as_bool(get_config("email/cancellation_email/include_admins"), default=True):
        for admin_email in as_csv(get_config("email/cancellation_email/admin_emails")):
            send_email(
                admin_email,
                f"Cancellation: {resource.get('name', 'resource')}",
                cancellation_body(reservation, resource, actor_name),
            )


def send_reminders() -> int:
    if not as_bool(get_config("email/reminders/enabled"), default=False):
        return 0
    hours_list = [float(h) for h in as_csv(get_config("email/reminders/hours_before"))]
    if not hours_list:
        hours_list = [24.0]
    earliest_hours = min(hours_list)
    now = datetime.now(UTC)
    sent = 0
    for reservation in list_upcoming_reservations():
        if reservation.get("reminder_sent"):
            continue
        start = parse_dt(reservation["startDate"])
        if not start:
            continue
        start_utc = start.astimezone(UTC)
        if now >= start_utc - timedelta(hours=earliest_hours) and now < start_utc:
            resource = reservation.get("resource") or {}
            if send_email(
                reservation.get("userEmail", ""),
                f"Upcoming reservation: {resource.get('name', 'resource')}",
                reminder_body(reservation, resource),
            ):
                mark_reminder_sent(reservation["referenceNumber"])
                sent += 1
    return sent
