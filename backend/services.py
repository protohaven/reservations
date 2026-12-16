"""Higher-level reservation/resource operations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from .config import get_config
from .db import (
    TZ,
    create_reservation,
    delete_reservation,
    get_resource,
    get_user,
    is_admin_user,
    is_automation_user,
    list_reservations,
    list_resources,
    parse_dt,
    resource_area,
)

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
    existing = list_reservations(user_id=int(user["id"]))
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


def can_bypass_limits(user_id: int) -> bool:
    return is_admin_user(user_id) or is_automation_user(user_id)


def validate_reservation_input(
    data: dict[str, Any],
) -> tuple[list[int], datetime, datetime]:
    start = parse_dt(data.get("startDateTime") or data.get("startDate"))
    end = parse_dt(data.get("endDateTime") or data.get("endDate"))
    if not start or not end:
        raise ValueError("startDateTime and endDateTime are required")
    if end <= start:
        raise ValueError("endDateTime must be after startDateTime")

    requested_resource_id = data.get("resourceId")
    area = data.get("area")
    requested_ids = data.get("resourceIds") or data.get("resources")

    resource_ids: list[int] = []
    if requested_resource_id is not None:
        resource_ids = [int(requested_resource_id)]
    elif area:
        area_clean = str(area)
        resource_ids = [
            int(r["resourceId"])
            for r in list_resources()
            if resource_area(r).lower() == area_clean.lower()
        ]
        if not resource_ids:
            raise ValueError(f"No reservable resources found in area '{area}'")
    elif requested_ids:
        resource_ids = [int(rid) for rid in requested_ids]
    else:
        raise ValueError("resourceId or area is required")

    unique_ids = list(dict.fromkeys(resource_ids))
    for rid in unique_ids:
        resource = get_resource(rid)
        if not resource:
            raise ValueError(f"Unknown resourceId {rid}")
        if int(resource.get("statusId", 1)) != 1:
            raise ValueError(f"Resource '{resource['name']}' is not available")
    return unique_ids, start, end


def make_reservations(
    user_id: int,
    resource_ids: list[int],
    start: datetime,
    end: datetime,
    title: str,
    description: str | None,
    bypass_limits: bool = False,
) -> list[dict[str, Any]]:
    user = get_user(user_id)
    if not user:
        raise ValueError("Unknown user")
    if not bypass_limits and not can_bypass_limits(user_id):
        _enforce_user_limits(user, start, (end - start).total_seconds() / 3600.0)
    out = []
    for rid in resource_ids:
        out.append(
            create_reservation(
                user_id, rid, start, end, title=title, description=description
            )
        )
    return out


def cancel_reservation(reference_number: str, actor: dict[str, Any]) -> dict[str, Any]:
    reservation = delete_reservation(reference_number)
    if not reservation:
        raise ValueError("Reservation not found")
    if not actor.get("isAdmin") and int(actor["id"]) != int(reservation["userId"]):
        raise PermissionError("You can only cancel your own reservations")
    return reservation


def grouped_resources() -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for resource in list_resources():
        area = resource_area(resource) or "Unassigned"
        out.setdefault(area, []).append(resource)
    return dict(sorted(out.items()))
