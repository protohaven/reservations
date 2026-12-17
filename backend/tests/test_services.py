"""Tests for reservation services and business-hours limit handling."""

from datetime import datetime

from backend.db import TZ
from backend.services import business_minutes


def test_business_minutes_counts_only_inside_business_hours():
    start = datetime(2026, 1, 10, 9, 0, tzinfo=TZ)
    end = datetime(2026, 1, 10, 11, 0, tzinfo=TZ)
    assert business_minutes(start, end) == 60


def test_business_minutes_ignores_entirely_off_hours_reservations():
    start = datetime(2026, 1, 10, 22, 0, tzinfo=TZ)
    end = datetime(2026, 1, 11, 2, 0, tzinfo=TZ)
    assert business_minutes(start, end) == 0
