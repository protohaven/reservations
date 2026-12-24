"""Two-way sync between this service and an external Booked Scheduler API.

Reservations created in Booked are polled in and mirrored into the local SQLite
store so they appear in the local UI and APIs. In the other direction, local
calendar creations, edits and deletions are queued in an outbox and pushed to
Booked, with failed pushes retried on the next sync run.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from urllib.parse import quote, urljoin

import requests

from .config import as_bool, get_config
from .db import (
    bump_booked_change_attempts,
    delete_booked_change,
    delete_stale_booked_reservations,
    enqueue_booked_change,
    list_booked_changes,
    parse_dt,
    set_booked_reference,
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
# Epoch seconds of the next scheduled poll, kept by the background scheduler so
# the app can tell how long a queued change has to wait. None until the
# scheduler plans a run (or when no scheduler loop is running).
_next_sync_at: Optional[float] = None


def sync_enabled() -> bool:
    """Return whether polling from an external Booked API is configured."""
    return as_bool(get_config("booked/sync/enabled"), default=False) and bool(
        sync_base_url()
    )


def sync_base_url() -> str:
    return str(get_config("booked/sync/base_url") or "").strip()


def reservation_url_template() -> str:
    """Return the Booked web UI link template for a reservation reference.

    ``{reference}`` is replaced with the reservation's Booked reference number
    so the app can link to a synced reservation. Deployments hosting the web UI
    apart from the REST API can set ``booked/reservation_url``; otherwise the
    web root is read off ``booked/sync/base_url`` (``…/Web/Services/`` shares
    its host with the UI). One of the two has to be configured; there is no
    built-in scheduler to fall back on.
    """
    configured = str(get_config("booked/reservation_url") or "").strip()
    if configured:
        return configured
    base = sync_base_url()
    marker = "/web/"
    index = base.lower().find(marker)
    if index <= 0:
        raise RuntimeError(
            "Booked reservation links need booked/reservation_url or a "
            "booked/sync/base_url under a /Web/ path"
        )
    return f"{base[:index]}/Web/reservation/?referenceNumber={{reference}}"


def push_enabled() -> bool:
    """Return whether local changes should be mirrored out to Booked."""
    return sync_enabled() and as_bool(
        get_config("booked/sync/push_enabled"), default=True
    )


def set_next_sync_at(when: Optional[float]) -> None:
    """Record when the background scheduler will next poll Booked."""
    global _next_sync_at  # pylint: disable=global-statement
    _next_sync_at = when


def next_sync_at() -> Optional[str]:
    """ISO timestamp of the next planned Booked poll, or None if unscheduled."""
    if _next_sync_at is None:
        return None
    return datetime.fromtimestamp(_next_sync_at, UTC).isoformat()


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


def _reservation_item_url(reference_number: str) -> str:
    base = sync_base_url()
    if not base:
        raise RuntimeError("booked/sync/base_url is not configured")
    return urljoin(
        base.rstrip("/") + "/", f"Reservations/{quote(str(reference_number), safe='')}"
    )


def booked_push_payload(record: dict[str, Any]) -> dict[str, Any]:
    """Build the Booked reservation payload for a local reservation record."""
    return {
        "referenceNumber": str(record.get("referenceNumber") or ""),
        "resourceId": record.get("resourceId"),
        "userId": record.get("userId"),
        "userEmail": str(record.get("userEmail") or ""),
        "userName": str(record.get("userName") or ""),
        "userRoles": list(record.get("userRoles") or []),
        "title": str(record.get("title") or "Reservation"),
        "description": str(record.get("description") or ""),
        "startDateTime": record.get("startDate"),
        "endDateTime": record.get("endDate"),
    }


def _response_reference(response: Any) -> str:
    """Pull the Booked reference number out of a create response."""
    if not isinstance(response, dict):
        return ""
    for key in ("referenceNumber", "reference_number"):
        value = response.get(key)
        if value:
            return str(value)
    for key in ("reservation", "reservations"):
        nested = response.get(key)
        if isinstance(nested, dict):
            found = _response_reference(nested)
        elif isinstance(nested, list) and nested:
            found = _response_reference(nested[0])
        else:
            found = ""
        if found:
            return found
    return ""


def push_booked_payload(payload: dict[str, Any]) -> Any:
    """POST an already-built Booked reservation payload to ``Reservations/``."""
    url = _reservations_url()
    resp = requests.post(
        url,
        headers={**_headers(), "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    if resp.status_code == 404:
        raise RuntimeError(
            f"Booked API returned 404 for {url}; check booked/sync/base_url "
            "(Booked's REST API lives under /Web/Services/)"
        )
    resp.raise_for_status()
    try:
        return resp.json()
    except ValueError:
        return None


def push_reservation(record: dict[str, Any]) -> Any:
    """Create a reservation on the Booked API from a local reservation record."""
    return push_booked_payload(booked_push_payload(record))


def delete_booked_reservation(reference_number: str) -> bool:
    """Delete a reservation from the Booked API; an unknown one counts as gone."""
    url = _reservation_item_url(reference_number)
    resp = requests.delete(url, headers=_headers(), timeout=30)
    if resp.status_code == 404:
        return False
    resp.raise_for_status()
    return True


def flush_outbox() -> dict[str, int]:
    """Push queued local changes to Booked, keeping any that fail for retry."""
    if not push_enabled():
        return {"pushed": 0, "failed": 0}
    pushed = 0
    failed = 0
    for entry in list_booked_changes():
        reference = str(entry["reference_number"])
        booked_reference = entry.get("booked_reference") or ""
        try:
            if entry["action"] == "delete":
                # Only reservations we know reached Booked have a remote copy.
                if booked_reference:
                    delete_booked_reservation(booked_reference)
            else:
                try:
                    record = json.loads(entry.get("payload") or "{}")
                except ValueError:
                    record = {}
                if not record:
                    raise RuntimeError("outbox entry has no reservation payload")
                # Editing a pushed booking replaces its remote copy: Booked's
                # REST API cannot update a reservation in place.
                if booked_reference:
                    delete_booked_reservation(booked_reference)
                response = push_booked_payload(record)
                remote_reference = (
                    _response_reference(response) or booked_reference or reference
                )
                set_booked_reference(reference, remote_reference)
            delete_booked_change(reference)
            pushed += 1
        except Exception as exc:  # pylint: disable=broad-except
            failed += 1
            bump_booked_change_attempts(reference, str(exc))
            log.warning(
                "Could not mirror reservation %s to Booked (%s): %s",
                reference,
                entry["action"],
                exc,
            )
    return {"pushed": pushed, "failed": failed}


def mirror_reservations_to_booked(
    *,
    upserts: Iterable[dict[str, Any]] = (),
    deletes: Iterable[dict[str, Any]] = (),
) -> dict[str, int]:
    """Queue local reservation changes and try to push them straight away.

    Failures stay in the outbox and are retried by the background sync, so a
    Booked outage never blocks booking or cancelling locally.
    """
    if not push_enabled():
        return {"pushed": 0, "failed": 0}
    for record in deletes:
        reference = str(record.get("referenceNumber") or "")
        if not reference:
            continue
        enqueue_booked_change(
            reference,
            "delete",
            booked_reference=record.get("bookedReference"),
        )
    for record in upserts:
        reference = str(record.get("referenceNumber") or "")
        if not reference:
            continue
        enqueue_booked_change(
            reference,
            "upsert",
            payload=json.dumps(booked_push_payload(record)),
            booked_reference=record.get("bookedReference"),
        )
    return flush_outbox()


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
            "pushed": 0,
            "push_failed": 0,
        }
    now = now or datetime.now(UTC)
    lookback_days = float(get_config("booked/sync/lookback_days", 30))
    lookahead_days = float(get_config("booked/sync/lookahead_days", 180))
    window_start = now - timedelta(days=lookback_days)
    window_end = now + timedelta(days=lookahead_days)

    # Push local changes first so a booking made here is on Booked before the
    # poll below reads Booked back.
    outbox = flush_outbox()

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
        "Booked reservation sync complete: fetched=%d upserted=%d skipped=%d "
        "deleted=%d pushed=%d push_failed=%d",
        len(fetched),
        upserted,
        skipped,
        deleted,
        outbox["pushed"],
        outbox["failed"],
    )
    return {
        "enabled": True,
        "fetched": len(fetched),
        "upserted": upserted,
        "skipped": skipped,
        "deleted": deleted,
        "pushed": outbox["pushed"],
        "push_failed": outbox["failed"],
    }
