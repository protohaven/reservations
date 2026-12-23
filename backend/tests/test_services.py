"""Tests for reservation services and business-hours limit handling."""

from datetime import datetime, timedelta

import pytest

from backend import services
from backend.db import TZ
from backend.services import LimitError, _enforce_user_limits, business_minutes


def test_business_minutes_counts_only_inside_business_hours():
    start = datetime(2026, 1, 10, 9, 0, tzinfo=TZ)
    end = datetime(2026, 1, 10, 11, 0, tzinfo=TZ)
    assert business_minutes(start, end) == 60


def test_business_minutes_ignores_entirely_off_hours_reservations():
    start = datetime(2026, 1, 10, 22, 0, tzinfo=TZ)
    end = datetime(2026, 1, 11, 2, 0, tzinfo=TZ)
    assert business_minutes(start, end) == 0


# A multi-tool booking is one record per tool, and each of those records counts
# against the limits separately.
USER = {"id": "user-1", "email": "ada@example.org", "roles": []}


def _booking_window():
    tomorrow = (datetime.now(TZ) + timedelta(days=1)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    return tomorrow, tomorrow + timedelta(hours=2)


def _existing_records(start, end, count):
    return [
        {
            "referenceNumber": f"R{i}",
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
        }
        for i in range(count)
    ]


def _patch_limits_and_records(monkeypatch, limits, records):
    monkeypatch.setattr(services, "_limits_for", lambda _user: dict(limits))
    monkeypatch.setattr(services, "list_reservations", lambda **_kwargs: list(records))


def test_active_limit_counts_each_tool_of_a_multi_tool_booking(monkeypatch):
    start, end = _booking_window()
    _patch_limits_and_records(
        monkeypatch,
        {"max_active": 4},
        _existing_records(start, end, 3),
    )

    # Three tools at once take the user past the limit of four upcoming bookings.
    with pytest.raises(LimitError):
        _enforce_user_limits(USER, start, end, additional=3)
    # A single tool still fits.
    _enforce_user_limits(USER, start, end, additional=1)


def test_weekly_limit_counts_each_tool_of_a_multi_tool_booking(monkeypatch):
    start, end = _booking_window()
    _patch_limits_and_records(
        monkeypatch,
        {"max_per_week": 3},
        _existing_records(start, end, 2),
    )

    with pytest.raises(LimitError):
        _enforce_user_limits(USER, start, end, additional=2)
    _enforce_user_limits(USER, start, end, additional=1)


def test_duration_limit_applies_to_each_tool_not_their_total(monkeypatch):
    start, end = _booking_window()
    _patch_limits_and_records(monkeypatch, {"max_duration_hours": 2}, [])

    # Three tools for two hours each is fine: the duration cap is per record.
    _enforce_user_limits(USER, start, end, additional=3)

    longer_end = start + timedelta(hours=3)
    with pytest.raises(LimitError):
        _enforce_user_limits(USER, start, longer_end, additional=1)


def test_making_several_tools_checks_every_one_against_the_limits(monkeypatch):
    start, end = _booking_window()
    calls = []
    monkeypatch.setattr(
        services,
        "_enforce_user_limits",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    monkeypatch.setattr(
        services,
        "create_reservation",
        lambda _user, resource, *_args, **_kwargs: {
            "resourceId": resource["resourceId"]
        },
    )

    resources = [{"resourceId": 1}, {"resourceId": 2}, {"resourceId": 3}]
    services.make_reservations(
        USER,
        resources,
        start,
        end,
        title="Ada Lovelace",
        description="",
        bypass_limits=False,
    )

    assert calls == [((USER, start, end), {"additional": 3})]


def test_area_color_uses_the_first_colour_its_tools_carry():
    # The Airtable sync copies the area's colour onto each of its tools, so any
    # tool in the area reports the same colour for the whole area.
    resources = [
        {"name": "Table Saw", "color": ""},
        {"name": "Planer", "color": "#68c8e1"},
        {"name": "Band Saw", "color": "#68c8e1"},
    ]
    assert services.area_color(resources) == "#68c8e1"


def test_area_color_is_blank_when_no_tool_has_one():
    assert services.area_color([{"name": "Table Saw", "color": None}]) == ""
    assert services.area_color([]) == ""
