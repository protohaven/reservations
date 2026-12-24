"""Two-way sync between this service and an external Booked Scheduler API.

Reservations created in Booked are polled in and mirrored into the local SQLite
store so they appear in the local UI and APIs. In the other direction, local
calendar creations, edits and deletions are queued in an outbox and pushed to
Booked, with failed pushes retried on the next sync run.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from urllib.parse import quote, unquote, urljoin

import requests

from .config import as_bool, get_config
from .db import (
    LOCAL_REFERENCE_PATTERN,
    bump_booked_change_attempts,
    delete_booked_change,
    delete_stale_booked_reservations,
    enqueue_booked_change,
    get_reservation_by_ref,
    list_booked_changes,
    parse_dt,
    set_booked_reference,
    upsert_booked_reservation,
)
from .resource_cache import cache as resource_cache

UTC = timezone.utc
log = logging.getLogger("booked_sync")

# Booked reservation payloads usually carry only a userId, so the owner's name
# is looked up from Booked's user list. The same directory resolves the Booked
# user id of a local reservation's owner (by email) when pushing it out. Both
# maps are cached between sync runs; refreshing them is best-effort so a
# missing permission never breaks the pull.
USER_REFRESH_SECONDS = 6 * 60 * 60
_user_cache: dict[str, Any] = {
    "names": {},
    "ids_by_email": {},
    "refreshed_at": None,
    "loaded": False,
}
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
    so the app can link to a synced reservation. Booked's reservation page
    reads it from the ``rn`` query parameter (``QueryStringKeys::
    REFERENCE_NUMBER``); any other parameter name is ignored and Booked shows
    the reservation form instead of the booking. The web root is read off
    ``booked/sync/base_url`` (``…/Web/Services/`` shares its host with the
    UI); a base URL that is not under ``/Web/`` gives no web root to link to.
    """
    base = sync_base_url()
    marker = "/web/"
    index = base.lower().find(marker)
    if index <= 0:
        raise RuntimeError(
            "Booked reservation links need a booked/sync/base_url under a /Web/ path"
        )
    return f"{base[:index]}/Web/reservation/?rn={{reference}}"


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
    """Pull the Booked reference number out of a create response.

    Booked answers a create with ``{"referenceNumber": …}``, but a wrapper or
    an older build may nest the reservation, return a list of them, or only
    point at the new booking through its links. Any of those carry the
    reference Booked assigned, which is what the UI link needs.
    """
    if isinstance(response, list):
        for item in response:
            found = _response_reference(item)
            if found:
                return found
        return ""
    if not isinstance(response, dict):
        return ""
    for key in ("referenceNumber", "reference_number"):
        value = response.get(key)
        if value:
            return str(value)
    for key in ("reservation", "reservations", "data", "result"):
        nested = response.get(key)
        if isinstance(nested, (dict, list)):
            found = _response_reference(nested)
            if found:
                return found
    links = response.get("links")
    if isinstance(links, list):
        for link in links:
            href = str(link.get("href") or "") if isinstance(link, dict) else ""
            match = re.search(r"/Reservations/([^/?#]+)", href) or re.search(
                r"[?&]rn=([^&#]+)", href
            )
            if match:
                return unquote(match.group(1))
    return ""


def _response_snippet(response: Any) -> str:
    """Short text of a Booked response, for error messages and logs."""
    try:
        return json.dumps(response, sort_keys=True)[:200]
    except (TypeError, ValueError):
        return str(response)[:200]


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
    except ValueError as exc:
        # A redirect to a login page, or a PHP error page, still comes back as
        # a 2xx. Treat anything that is not Booked's JSON as a failed push
        # instead of recording a booking Booked never made.
        body = str(getattr(resp, "text", "") or "").strip()[:200]
        raise RuntimeError(
            f"Booked API did not return JSON from {url}: {body!r}"
        ) from exc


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
                    # A change queued without a snapshot (the reference repair
                    # at startup) is pushed from the reservation as it stands.
                    current = get_reservation_by_ref(reference)
                    if not current:
                        raise RuntimeError("outbox entry has no reservation payload")
                    record = booked_push_payload(current)
                payload = _push_owner(record, known_remote=bool(booked_reference))
                if not booked_reference:
                    # Booked may already hold this booking: the earlier push
                    # could have succeeded without leaving us its reference.
                    # Adopt that booking instead of booking the slot twice.
                    adopted = _find_booked_reference(payload)
                    if adopted:
                        set_booked_reference(reference, adopted)
                        delete_booked_change(reference)
                        pushed += 1
                        continue
                # Editing a pushed booking replaces its remote copy: Booked's
                # REST API cannot update a reservation in place.
                if booked_reference:
                    delete_booked_reservation(booked_reference)
                response = push_booked_payload(payload)
                if isinstance(response, dict) and response.get("isPendingApproval"):
                    # Booked hides pending bookings from its calendar until an
                    # admin approves them, which looks like a missing booking.
                    log.warning(
                        "Booked is holding reservation %s for approval", reference
                    )
                remote_reference = _response_reference(response)
                if not remote_reference:
                    # Booked accepted the POST but did not name the booking it
                    # made. Look it up rather than mistaking our own reference
                    # for a Booked one (which made the UI link to nothing).
                    remote_reference = _find_booked_reference(payload)
                if not remote_reference:
                    raise RuntimeError(
                        "Booked created the reservation but returned no reference "
                        f"number: {_response_snippet(response)}"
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


def _user_email(user: dict[str, Any]) -> str:
    """Email address of a Booked user record, lower-cased for matching."""
    for key in ("emailAddress", "email"):
        value = str(user.get(key) or "").strip()
        if value:
            return value.lower()
    return ""


def refresh_user_names(force: bool = False) -> dict[str, str]:
    """Refresh the Booked user maps, keeping stale values on failure.

    Two views of the same ``Users/`` read: the id -> display name map used
    when importing reservations, and the email -> id map needed to file a
    booking pushed from here under the member's own Booked account.
    """
    now = datetime.now(UTC)
    refreshed_at = _user_cache.get("refreshed_at")
    if (
        not force
        and _user_cache.get("names")
        and refreshed_at
        and (now - refreshed_at).total_seconds() < USER_REFRESH_SECONDS
    ):
        return _user_cache.get("names") or {}
    try:
        users = fetch_booked_users()
    except Exception as exc:  # pylint: disable=broad-except
        log.warning("Could not refresh Booked user names: %s", exc)
        return _user_cache.get("names") or {}
    names: dict[str, str] = {}
    ids_by_email: dict[str, str] = {}
    for user in users:
        if not isinstance(user, dict):
            continue
        user_id = str(user.get("id") or user.get("userId") or "").strip()
        if not user_id:
            continue
        name = _display_name(user)
        if name:
            names[user_id] = name
        email = _user_email(user)
        if email:
            ids_by_email[email] = user_id
    _user_cache["names"] = names
    _user_cache["ids_by_email"] = ids_by_email
    _user_cache["loaded"] = True
    _user_cache["refreshed_at"] = now
    return names


def _push_owner(payload: dict[str, Any], *, known_remote: bool) -> dict[str, Any]:
    """Rewrite a push payload's ``userId`` into Booked's own user id space.

    Our local user ids are OIDC subjects (a Neon account id or ``dev:...``),
    not Booked user ids. Booked reads ``userId`` with ``intval()`` and refuses
    the reservation outright when that comes back empty
    (``InvalidReservationData``), so a booking pushed from here never appeared
    in Booked at all. Match the owner's email against Booked's user list
    instead; when the member has no Booked account, drop the field so Booked
    files the booking under the API user rather than rejecting it or blaming
    some other member's id.
    """
    out = dict(payload)
    email = str(out.get("userEmail") or "").strip()
    if email:
        refresh_user_names()
        ids = _user_cache.get("ids_by_email") or {}
        if not ids and not _user_cache.get("loaded"):
            raise RuntimeError(
                "Could not read Booked's user list to match "
                f"{email} to a Booked account"
            )
        booked_id = ids.get(email.lower())
        if booked_id:
            out["userId"] = int(booked_id)
            return out
        out.pop("userId", None)
        log.warning(
            "No Booked user matches %s; booking %s under the API user",
            email,
            out.get("referenceNumber") or "reservation",
        )
        return out
    raw_id = str(out.get("userId") or "").strip()
    if known_remote and raw_id.isdigit() and int(raw_id) > 0:
        # The owner came from Booked in the first place (an imported booking),
        # so the id is already one Booked understands.
        return out
    out.pop("userId", None)
    return out


def _is_local_reference(reference: str) -> bool:
    """Whether ``reference`` is one of the ids this service generates itself."""
    return bool(re.fullmatch(LOCAL_REFERENCE_PATTERN, str(reference or "").strip()))


def _find_booked_reference(payload: dict[str, Any]) -> str:
    """Reference of an already-created Booked booking at this resource and time.

    Used to recover when Booked created a reservation but its response did not
    carry the reference, and to avoid booking the same slot twice after a lost
    link. Matching is on resource plus exact start/end, of which Booked will
    never hold two.
    """
    start = parse_dt(payload.get("startDateTime"))
    end = parse_dt(payload.get("endDateTime"))
    resource_id = payload.get("resourceId")
    if not start or not end or resource_id in (None, ""):
        return ""
    try:
        items = fetch_booked_reservations(
            start - timedelta(minutes=1), end + timedelta(minutes=1)
        )
    except Exception as exc:  # pylint: disable=broad-except
        log.warning("Could not look up a booking in Booked: %s", exc)
        return ""
    for item in items:
        if str(item.get("resourceId")) != str(resource_id):
            continue
        item_start = parse_dt(item.get("startDate") or item.get("startDateTime"))
        item_end = parse_dt(item.get("endDate") or item.get("endDateTime"))
        if not item_start or not item_end:
            continue
        if abs((item_start - start).total_seconds()) > 60:
            continue
        if abs((item_end - end).total_seconds()) > 60:
            continue
        reference = str(item.get("referenceNumber") or "").strip()
        if reference and not _is_local_reference(reference):
            return reference
    return ""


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
