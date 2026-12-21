"""Send mail through the Gmail API using a delegated service account.

This mirrors how `protohaven_api` sends mail (see `send_email` in
`protohaven_api/integrations/comms.py`): a Google service account with
domain-wide delegation impersonates the From address and calls
`gmail.users.messages.send`.

Setup docs:
- Domain-wide delegation: https://admin.google.com/ac/owl/domainwidedelegation
- Delegating authority: https://developers.google.com/identity/protocols/oauth2/service-account#delegatingauthority
"""

from __future__ import annotations

import base64
import logging
from email.mime.text import MIMEText

from google.auth.exceptions import (  # pylint: disable=no-name-in-module
    GoogleAuthError,
)
from google.oauth2 import service_account  # pylint: disable=no-name-in-module
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .config import as_csv, get_config

log = logging.getLogger(__name__)

DEFAULT_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def _credentials(from_addr: str):
    token_path = get_config("email/gmail/token_path", "token.json")
    # Domain-wide delegation restricts which scopes the service account may
    # request; only mail sending is granted there, so request exactly that.
    scopes = as_csv(get_config("email/gmail/scopes")) or [DEFAULT_SCOPE]
    creds = service_account.Credentials.from_service_account_file(
        token_path
    ).with_scopes(scopes)
    # Impersonate the From address; it must live in the delegated Workspace
    # domain for the send to be accepted.
    return creds.with_subject(from_addr)


def send_via_gmail_api(subject: str, body: str, to: str, html: bool = False) -> bool:
    """Send one message; returns False (and logs) when delivery fails."""
    from_addr = str(get_config("email/from", "reservations@protohaven.org"))
    try:
        service = build("gmail", "v1", credentials=_credentials(from_addr))
        msg = MIMEText(body, "html" if html else "plain")
        msg["Subject"] = subject
        msg["From"] = from_addr
        msg["To"] = to
        (
            service.users()  # pylint: disable=no-member
            .messages()  # pylint: disable=no-member
            .send(
                userId=from_addr,
                body={"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()},
            )
            .execute()
        )
    except (HttpError, GoogleAuthError, OSError, ValueError) as exc:
        log.error("Failed to send email to %s: %s", to, exc)
        return False
    log.info("Sent email '%s' to %s", subject, to)
    return True
