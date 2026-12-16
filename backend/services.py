"""Higher-level reservation/resource operations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .config import get_config
from .db import TZ, create_reservation, delete_reservation, list_reservations, parse_dt
from .resource_cache import cache as resource_cache

UTC = timezone.utc


class LimitError(RuntimeError):
    pass


def _limits_for(user: dict[str, Any]) -> dict[str, Any]:
    defaults = dict(get_config("reservations/limits/default") or {})
    overrides = get_config("reservations/limits/overrides") or {}
    email = (user.get("email") or "").lower()
    roles = {str(r) for r in (user.get("roles") or [])}
    for key, override in overrides.items():
        if not isinstance(override, dict):
            continue
        if key.lower() == email or key in roles:
            defaults.update(override)
    return defaults


def _enforce_user_limits(
    user: dict[str, Any], start: datetime, duration_hours: float
) -> None:
    limits = _limits_for(user)
    max_duration = limits.get("max_duration_hours")
    if max_duration not in (None, 0) and duration_hours > float(max_duration):
        raise LimitError(
            f"Reservation exceeds the maximum duration of {max_duration} hours"
        )
    lead_days = limits.get("lead_time_days")
    if lead_days not in (None, 0):
        now = datetime.now(UTC)
        if start > now + timedelta(days=float(lead_days)):
            raise LimitError(
                f"Reservations may only be made up to {lead_days} days in advance"
            )

    now = datetime.now(UTC)
    existing = list_reservations(user_id=str(user.get("id") or user.get("sub")))
    max_active = limits.get("max_active")
    if max_active not in (None, 0):
        active = [
            r
            for r in existing
            if parse_dt(r["endDate"]) and parse_dt(r["endDate"]) > now
        ]
        if len(active) >= int(max_active):
            raise LimitError(
                f"You already have {len(active)} upcoming reservation(s); limit is {max_active}"
            )
    max_week = limits.get("max_per_week")
    if max_week not in (None, 0):
        local_start = start.astimezone(TZ)
        week_start = (local_start - timedelta(days=local_start.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        week_end = week_start + timedelta(days=7)
        this_week = [
            r
            for r in existing
            if parse_dt(r["startDate"])
            and week_start <= parse_dt(r["startDate"]).astimezone(TZ) < week_end
        ]
        if len(this_week) >= int(max_week):
            raise LimitError(
                f"You already have {len(this_week)} reservation(s) this week; limit is {max_week}"
            )


def can_bypass_limits(user: dict[str, Any]) -> bool:
    if user.get("isAdmin"):
        return True
    user_id = str(user.get("id") or user.get("sub") or "")
    return user_id == str(get_config("booked/automation_user_id", 103))


def validate_reservation_input(
    data: dict[str, Any],
) -> tuple[list[dict[str, Any]], datetime, datetime]:
    start = parse_dt(data.get("startDateTime") or data.get("startDate"))
    end = parse_dt(data.get("endDateTime") or data.get("endDate"))
    if not start or not end:
        raise ValueError("startDateTime and endDateTime are required")
    if end <= start:
        raise ValueError("endDateTime must be after startDateTime")

    requested_resource_id = data.get("resourceId")
    area = data.get("area")
    requested_ids = data.get("resourceIds") or data.get("resources")

    resources: list[dict[str, Any]] = []
    if requested_resource_id is not None:
        resource = resource_cache.get_resource(int(requested_resource_id))
        if not resource:
            raise ValueError(f"Unknown resourceId {requested_resource_id}")
        resources = [resource]
    elif area:
        area_clean = str(area)
        resources = [
            r
            for r in resource_cache.list_resources()
            if (r.get("area") or "").lower() == area_clean.lower()
        ]
        if not resources:
            raise ValueError(f"No reservable resources found in area '{area}'")
    elif requested_ids:
        for rid in requested_ids:
            resource = resource_cache.get_resource(int(rid))
            if not resource:
                raise ValueError(f"Unknown resourceId {rid}")
            resources.append(resource)
    else:
        raise ValueError("resourceId or area is required")

    unique = {int(r["resourceId"]): r for r in resources}
    for resource in unique.values():
        if int(resource.get("statusId", 1)) != 1:
            raise ValueError(f"Resource '{resource['name']}' is not available")
    return list(unique.values()), start, end


def make_reservations(
    user: dict[str, Any],
    resources: list[dict[str, Any]],
    start: datetime,
    end: datetime,
    title: str,
    description: str | None,
    bypass_limits: bool | None = None,
) -> list[dict[str, Any]]:
    if bypass_limits is None:
        bypass_limits = can_bypass_limits(user)
    if not bypass_limits:
        _enforce_user_limits(user, start, (end - start).total_seconds() / 3600.0)
    out = []
    for resource in resources:
        out.append(
            create_reservation(
                user, resource, start, end, title=title, description=description
            )
        )
    return out


def cancel_reservation(reference_number: str, actor: dict[str, Any]) -> dict[str, Any]:
    reservation = delete_reservation(reference_number)
    if not reservation:
        raise ValueError("Reservation not found")
    actor_id = str(actor.get("id") or actor.get("sub") or "")
    if not actor.get("isAdmin") and actor_id != str(reservation["userId"]):
        raise PermissionError("You can only cancel your own reservations")
    return reservation


def grouped_resources() -> dict[str, list[dict[str, Any]]]:
    return resource_cache.grouped_by_area()
