"""Tests for outbound email (console and Gmail API backends)."""

import base64
import logging
from datetime import datetime, timedelta, timezone
from email import message_from_string
from unittest import mock

from googleapiclient.errors import HttpError

from backend import gmail, notifications


def _config(values):
    """Patch get_config in a module with a path -> value mapping."""

    def fake(path=None, default=None):
        return values.get(path, default)

    return mock.patch.object(notifications, "get_config", side_effect=fake)


def _gmail_config(values):
    def fake(path=None, default=None):
        return values.get(path, default)

    return mock.patch.object(gmail, "get_config", side_effect=fake)


def test_console_backend_logs_message(caplog):
    with caplog.at_level(logging.INFO, logger="backend.notifications"):
        assert notifications.send_email("member@example.org", "Hi", "Body") is True
    assert "EMAIL to=member@example.org subject=Hi" in caplog.text


def test_empty_recipient_is_skipped():
    assert notifications.send_email("   ", "Hi", "Body") is False


def test_gmail_backend_uses_gmail_api():
    with _config(
        {"email/backend": "gmail", "email/from": "reservations@protohaven.org"}
    ):
        with mock.patch.object(
            notifications, "send_via_gmail_api", return_value=True
        ) as send:
            assert notifications.send_email("member@example.org", "Hi", "Body") is True
    send.assert_called_once_with("Hi", "Body", "member@example.org")


def test_email_override_redirects_all_mail():
    with mock.patch.dict(
        "os.environ", {"EMAIL_OVERRIDE": "qa-testing@protohaven.org"}, clear=False
    ):
        with _config({"email/backend": "gmail"}):
            with mock.patch.object(
                notifications, "send_via_gmail_api", return_value=True
            ) as send:
                notifications.send_email("member@example.org", "Hi", "Body")
    send.assert_called_once_with("Hi", "Body", "qa-testing@protohaven.org")


def test_send_via_gmail_api_encodes_message():
    service = mock.MagicMock()
    creds = mock.MagicMock()
    cfg = {
        "email/from": "reservations@protohaven.org",
        "email/gmail/token_path": "/secrets/token.json",
        "email/gmail/scopes": "https://www.googleapis.com/auth/gmail.send",
    }
    with _gmail_config(cfg):
        with mock.patch.object(
            gmail.service_account.Credentials,
            "from_service_account_file",
            return_value=creds,
        ) as from_file:
            with mock.patch.object(gmail, "build", return_value=service) as build:
                assert gmail.send_via_gmail_api("Subj", "Body text", "a@b.org") is True

    from_file.assert_called_once_with("/secrets/token.json")
    creds.with_scopes.assert_called_once_with(
        ["https://www.googleapis.com/auth/gmail.send"]
    )
    creds.with_scopes.return_value.with_subject.assert_called_once_with(
        "reservations@protohaven.org"
    )
    assert build.call_args.kwargs["credentials"] is not None
    assert build.call_args.args == ("gmail", "v1")

    send_call = service.users.return_value.messages.return_value.send
    kwargs = send_call.call_args.kwargs
    assert kwargs["userId"] == "reservations@protohaven.org"
    raw = base64.urlsafe_b64decode(kwargs["body"]["raw"]).decode()
    msg = message_from_string(raw)
    assert msg["Subject"] == "Subj"
    assert msg["From"] == "reservations@protohaven.org"
    assert msg["To"] == "a@b.org"
    assert "Body text" in msg.get_payload()


def test_send_via_gmail_api_reports_api_errors(caplog):
    cfg = {"email/from": "reservations@protohaven.org"}
    error = HttpError(mock.MagicMock(status=403), b"delegation denied")
    with _gmail_config(cfg):
        with mock.patch.object(gmail, "build", side_effect=error):
            with caplog.at_level(logging.ERROR, logger="backend.gmail"):
                assert gmail.send_via_gmail_api("Subj", "Body", "a@b.org") is False
    assert "Failed to send email to a@b.org" in caplog.text


def test_send_via_gmail_api_reports_missing_key(caplog):
    cfg = {"email/from": "reservations@protohaven.org"}
    with _gmail_config(cfg):
        with mock.patch.object(
            gmail.service_account.Credentials,
            "from_service_account_file",
            side_effect=FileNotFoundError("token.json"),
        ):
            with caplog.at_level(logging.ERROR, logger="backend.gmail"):
                assert gmail.send_via_gmail_api("Subj", "Body", "a@b.org") is False
    assert "Failed to send email to a@b.org" in caplog.text


def test_reminder_only_marked_after_successful_send():
    start = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    reservation = {
        "referenceNumber": "ref-1",
        "userEmail": "member@example.org",
        "startDate": start,
        "resource": {"name": "Woodshop"},
    }
    cfg = {
        "email/reminders/enabled": True,
        "email/reminders/hours_before": "24",
    }
    with mock.patch.object(
        notifications, "list_upcoming_reservations", return_value=[reservation]
    ):
        with _config(cfg):
            with mock.patch.object(
                notifications, "send_email", return_value=False
            ), mock.patch.object(notifications, "mark_reminder_sent") as mark:
                assert notifications.send_reminders() == 0
                mark.assert_not_called()
            with mock.patch.object(
                notifications, "send_email", return_value=True
            ), mock.patch.object(notifications, "mark_reminder_sent") as mark:
                assert notifications.send_reminders() == 1
                mark.assert_called_once_with("ref-1")
