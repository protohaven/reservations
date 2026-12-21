"""Poll an external Booked Scheduler API and mirror its reservations locally.

This is used when the reservation system runs alongside a legacy Booked
instance: reservations created in Booked are imported into the local SQLite
store so they appear in the local UI and APIs.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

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


BOOKED_API_SEGMENTS = ("Web", "Services")


def _normalize_base_url(base: str) -> str:
    """Point a configured Booked URL at its REST API root.

    Booked Scheduler serves its API under ``<install>/Web/Services/``. Operators
    commonly configure just the host (``https://reserve.protohaven.org``) or the
    legacy ``.../Web/Services/index.php`` path, both of which 404 or return a
    plain-text hint instead of JSON. Rewrite those to the canonical API root.
    """
    parts = urlsplit(base)
    segments = [seg for seg in parts.path.split("/") if seg]
    if segments and segments[-1].lower() == "index.php":
        segments.pop()
    if not segments:
        segments = list(BOOKED_API_SEGMENTS)
    elif [seg.lower() for seg in segments] == ["web"]:
        segments.append("Services")
    normalized_path = "/" + "/".join(segments) + "/"
    return urlunsplit((parts.scheme, parts.netloc, normalized_path, "", ""))


def _reservations_url() -> str:
    base = sync_base_url()
    if not base:
        raise RuntimeError("booked/sync/base_url is not configured")
    return urljoin(_normalize_base_url(base), "Reservations/")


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
            f"(Booked's REST API lives under /{'/'.join(BOOKED_API_SEGMENTS)}/)"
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
        or (str(email).split("@", 1)[0] if email else f"User {user_id}")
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
