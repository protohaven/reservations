"""Higher-level reservation/resource operations."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any, Collection

from .booked_sync import mirror_reservations_to_booked
from .config import get_config
from .db import (
    TZ,
    create_reservation,
    delete_reservation,
    get_reservation_by_ref,
    list_reservations,
    parse_dt,
)
from .db import update_reservation_group as db_update_reservation_group
from .resource_cache import cache as resource_cache

UTC = timezone.utc


class LimitError(RuntimeError):
    pass


def _business_hours() -> tuple[int, int]:
    return (
        int(get_config("reservations/business_hours/start", 10)),
        int(get_config("reservations/business_hours/end", 22)),
    )


def business_minutes(start: datetime, end: datetime) -> int:
    """Return the portion of ``start``/``end`` inside business hours.

    Business hours are interpreted in the reservation-local timezone (``TZ``)
    and default to 10:00-22:00.
    """
    if end <= start:
        return 0
    open_hour, close_hour = _business_hours()
    if open_hour >= close_hour:
        return 0
    start_local = start.astimezone(TZ)
    end_local = end.astimezone(TZ)
    total_minutes = 0
    day = start_local.date()
    while day <= end_local.date():
        open_dt = datetime.combine(day, time(open_hour), tzinfo=TZ)
        close_dt = datetime.combine(day, time(close_hour), tzinfo=TZ)
        overlap_start = max(start_local, open_dt)
        overlap_end = min(end_local, close_dt)
        if overlap_end > overlap_start:
            total_minutes += int((overlap_end - overlap_start).total_seconds() // 60)
        day += timedelta(days=1)
    return total_minutes


def _reservation_business_minutes(row: dict[str, Any]) -> int:
    start = parse_dt(row.get("startDate"))
    end = parse_dt(row.get("endDate"))
    if not start or not end:
        return 0
    return business_minutes(start, end)


def _has_business_time_between(
    row: dict[str, Any], window_start: datetime, window_end: datetime
) -> bool:
    start = parse_dt(row.get("startDate"))
    end = parse_dt(row.get("endDate"))
    if not start or not end:
        return False
    overlap_start = max(start, window_start)
    overlap_end = min(end, window_end)
    return (
        overlap_start < overlap_end and business_minutes(overlap_start, overlap_end) > 0
    )


def user_limit_summary(user: dict[str, Any]) -> dict[str, Any]:
    """Return weekly business-hour usage and remaining allowance for ``user``."""
    limits = _limits_for(user)
    max_week = limits.get("max_per_week")
    max_duration = limits.get("max_duration_hours")
    max_hours_per_week = None
    if max_week not in (None, 0) and max_duration not in (None, 0):
        max_hours_per_week = float(max_week) * float(max_duration)

    now_local = datetime.now(TZ)
    week_start = (now_local - timedelta(days=now_local.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    week_end = week_start + timedelta(days=7)

    used_minutes = 0
    for row in list_reservations(user_id=str(user.get("id") or user.get("sub"))):
        start = parse_dt(row.get("startDate"))
        end = parse_dt(row.get("endDate"))
        if not start or not end:
            continue
        overlap_start = max(start, week_start)
        overlap_end = min(end, week_end)
        if overlap_start < overlap_end:
            used_minutes += business_minutes(overlap_start, overlap_end)

    used_hours = used_minutes / 60.0
    remaining = None
    if max_hours_per_week is not None:
        remaining = max(0.0, max_hours_per_week - used_hours)
    return {
        "maxDurationHours": float(max_duration) if max_duration is not None else None,
        "maxActive": (
            int(max_active) if (max_active := limits.get("max_active")) else None
        ),
        "maxPerWeek": int(max_week) if max_week is not None else None,
        "maxHoursPerWeek": max_hours_per_week,
        "usedHoursThisWeek": round(used_hours, 2),
        "remainingHoursThisWeek": (
            round(remaining, 2) if remaining is not None else None
        ),
    }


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
    user: dict[str, Any],
    start: datetime,
    end: datetime,
    exclude_references: Collection[str] = (),
    additional: int = 1,
) -> None:
    """Check ``user`` may add ``additional`` records for ``start``/``end``.

    A multi-tool booking is stored as one record per tool, and every record
    counts against the reservation and weekly-hour limits on its own, so a
    booking of N tools adds N to each count.
    """
    added = max(int(additional), 1)
    limits = _limits_for(user)
    lead_days = limits.get("lead_time_days")
    if lead_days not in (None, 0):
        now = datetime.now(UTC)
        if start > now + timedelta(days=float(lead_days)):
            raise LimitError(
                f"Reservations may only be made up to {lead_days} days in advance"
            )

    business_duration_hours = business_minutes(start, end) / 60.0
    max_duration = limits.get("max_duration_hours")
    excluded = {str(ref) for ref in exclude_references if ref}
    existing = [
        r
        for r in list_reservations(user_id=str(user.get("id") or user.get("sub")))
        if str(r.get("referenceNumber")) not in excluded
    ]

    max_active = limits.get("max_active")
    if max_active not in (None, 0):
        now = datetime.now(UTC)
        active = [
            r
            for r in existing
            if parse_dt(r["endDate"])
            and parse_dt(r["endDate"]) > now
            and _reservation_business_minutes(r) > 0
        ]
        if len(active) + added > int(max_active):
            raise LimitError(
                f"You already have {len(active)} upcoming business-hours reservation(s); "
                f"adding {added} would exceed the limit of {max_active}"
            )

    max_week = limits.get("max_per_week")
    if max_week not in (None, 0):
        local_start = start.astimezone(TZ)
        week_start = (local_start - timedelta(days=local_start.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        week_end = week_start + timedelta(days=7)
        this_week = [
            r for r in existing if _has_business_time_between(r, week_start, week_end)
        ]
        if len(this_week) + added > int(max_week):
            raise LimitError(
                f"You already have {len(this_week)} business-hours reservation(s) this week; "
                f"adding {added} would exceed the limit of {max_week}"
            )

    # Compare the max duration only against business-hours time.
    if max_duration not in (None, 0) and business_duration_hours > float(max_duration):
        raise LimitError(
            f"Reservation exceeds the maximum business-hours duration of {max_duration} hours"
        )


def is_reservation_owner(record: dict[str, Any], viewer: dict[str, Any]) -> bool:
    """Whether ``record`` was booked by ``viewer``.

    Imported Booked bookings store Booked's own numeric user id rather than the
    OIDC id, so when the ids differ (or are missing) fall back to the email
    address both sides carry.
    """
    viewer_id = str(viewer.get("id") or viewer.get("sub") or "")
    user = record.get("user") or {}
    owner_id = str(record.get("userId") or user.get("id") or "")
    if viewer_id and owner_id and viewer_id == owner_id:
        return True
    viewer_email = str(viewer.get("email") or "").strip().lower()
    owner_email = (
        str(record.get("userEmail") or user.get("email") or "").strip().lower()
    )
    return bool(viewer_email) and viewer_email == owner_email


def can_manage_reservation(record: dict[str, Any], actor: dict[str, Any]) -> bool:
    """Whether ``actor`` may edit or cancel ``record``.

    Only admins (``auth/admin_roles``) act on somebody else's booking; everyone
    else is confined to their own.
    """
    return bool(actor.get("isAdmin")) or is_reservation_owner(record, actor)


def can_bypass_limits(user: dict[str, Any]) -> bool:
    if user.get("isAdmin"):
        return True
    user_id = str(user.get("id") or user.get("sub") or "")
    return user_id == str(get_config("booked/automation_user_id", 103))


def validate_reservation_input(
    data: dict[str, Any],
    *,
    allow_resource_ids: Collection[int] = (),
) -> tuple[list[dict[str, Any]], datetime, datetime]:
    """Resolve the requested tools and window for a reservation.

    ``allow_resource_ids`` lists resources already on the booking being edited:
    a tool that has since gone red can stay on its existing reservation even
    though it cannot be newly added.
    """
    allowed = {int(rid) for rid in allow_resource_ids}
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
            and int(r.get("statusId", 1)) == 1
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
        if (
            int(resource.get("statusId", 1)) != 1
            and int(resource["resourceId"]) not in allowed
        ):
            raise ValueError(f"Resource '{resource['name']}' is not available")
    return list(unique.values()), start, end


def make_reservations(
    user: dict[str, Any],
    resources: list[dict[str, Any]],
    start: datetime,
    end: datetime,
    *,
    title: str,
    description: str | None,
    bypass_limits: bool | None = None,
    reference_number: str | None = None,
) -> list[dict[str, Any]]:
    if bypass_limits is None:
        bypass_limits = can_bypass_limits(user)
    if not bypass_limits:
        _enforce_user_limits(user, start, end, additional=len(resources))
    out = []
    for index, resource in enumerate(resources):
        out.append(
            create_reservation(
                user,
                resource,
                start,
                end,
                title=title,
                description=description,
                # A mirrored booking keeps the reference number the other side
                # already uses, so the two stay linked.
                reference_number=reference_number if index == 0 else None,
            )
        )
    return out


def update_reservation(
    reference_number: str,
    actor: dict[str, Any],
    data: dict[str, Any],
) -> list[dict[str, Any]]:
    """Update a reservation and every record aggregated with it.

    Individual records from the same user with the same start/end time are one
    booking, so editing any of them re-tools and re-times the whole group.
    """
    existing = get_reservation_by_ref(reference_number)
    if not existing:
        raise ValueError("Reservation not found")
    if not can_manage_reservation(existing, actor):
        raise PermissionError("You can only edit your own reservations")

    group = _reservation_group(existing)
    group_refs = [str(r["referenceNumber"]) for r in group]
    resources, start, end = validate_reservation_input(
        data,
        allow_resource_ids=[int(r["resourceId"]) for r in group],
    )

    owner = {
        "id": existing["userId"],
        "sub": existing["userId"],
        "email": existing["userEmail"],
        "name": existing["userName"],
        "roles": existing["userRoles"],
        "isAdmin": False,
    }
    if not actor.get("isAdmin"):
        _enforce_user_limits(
            owner,
            start,
            end,
            exclude_references=group_refs,
            additional=len(resources),
        )

    if actor.get("isAdmin"):
        title = str(data.get("title") or existing["title"] or "Reservation")
        description = str(
            data.get("description")
            if data.get("description") is not None
            else existing["description"] or ""
        )
    else:
        title = str(existing["userName"] or existing["userEmail"] or "Reservation")
        description = str(existing["description"] or "")

    updated = db_update_reservation_group(
        group_refs,
        resources,
        start,
        end,
        title=title,
        description=description,
    )
    if not updated:
        raise ValueError("Reservation not found")
    # Mirror the edit onto Booked: every surviving record is re-pushed and any
    # tool dropped from the booking has its remote copy removed.
    updated_refs = {str(row["referenceNumber"]) for row in updated}
    removed = [row for row in group if str(row["referenceNumber"]) not in updated_refs]
    mirror_reservations_to_booked(upserts=updated, deletes=removed)
    return updated


def _reservation_group(existing: dict[str, Any]) -> list[dict[str, Any]]:
    """Return every record sharing ``existing``'s owner and start/end time."""
    start = str(existing.get("startDate") or "")
    end = str(existing.get("endDate") or "")
    group = [
        r
        for r in list_reservations(user_id=str(existing["userId"]))
        if str(r.get("startDate") or "") == start and str(r.get("endDate") or "") == end
    ]
    if not group:
        group = [existing]
    return group


def cancel_reservation(reference_number: str, actor: dict[str, Any]) -> dict[str, Any]:
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        raise ValueError("Reservation not found")
    if not can_manage_reservation(reservation, actor):
        raise PermissionError("You can only cancel your own reservations")
    deleted = delete_reservation(reference_number)
    if not deleted:
        raise ValueError("Reservation not found")
    return deleted


def grouped_resources() -> dict[str, list[dict[str, Any]]]:
    return resource_cache.grouped_by_area()


def area_color(resources: list[dict[str, Any]]) -> str:
    """Colour assigned to an area, from the area's Airtable record.

    The sync copies the area colour onto every tool in that area, so the first
    tool that carries one speaks for the whole area.
    """
    for resource in resources:
        color = str(resource.get("color") or "").strip()
        if color:
            return color
    return ""
