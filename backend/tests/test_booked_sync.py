"""Tests for polling reservations from an external Booked API."""

# pylint: disable=unused-argument

from datetime import datetime, timezone

from backend import booked_sync
from backend.db import get_reservation_by_ref, list_reservations
from backend.resource_cache import cache as resource_cache


def _booked_payload(**overrides):
    payload = {
        "referenceNumber": "BOOKED-1",
        "resourceId": 77,
        "userId": 103,
        "userid": 103,
        "userEmail": "system@protohaven.org",
        "userName": "System Reservations",
        "userRoles": ["Automation"],
        "title": "System Reserved",
        "description": "api.protohaven.org reservation",
        "startDate": "2026-02-01T10:00:00-05:00",
        "endDate": "2026-02-01T12:00:00-05:00",
        "resource": {
            "resourceId": 77,
            "name": "Laser Cutter",
            "area": "Laser",
            "toolCode": "LASER1",
            "color": "#ff0000",
            "customAttributes": [
                {"id": 2, "value": "Laser"},
                {"id": 3, "value": "LASER1"},
            ],
        },
    }
    payload.update(overrides)
    return payload


def test_normalize_reservation_uses_booked_snapshot(client):
    record = booked_sync.normalize_reservation(_booked_payload())
    assert record["referenceNumber"] == "BOOKED-1"
    assert record["resourceName"] == "Laser Cutter"
    assert record["resourceArea"] == "Laser"
    assert record["resourceToolCode"] == "LASER1"
    assert record["userEmail"] == "system@protohaven.org"


def test_normalize_reservation_falls_back_to_cached_resource(client):
    resource_cache.upsert_resource(
        {
            "resourceId": 88,
            "name": "Grinder",
            "customAttributes": [
                {"attributeId": 2, "attributeValue": "Metal"},
                {"attributeId": 3, "attributeValue": "GRIND1"},
            ],
        }
    )
    payload = _booked_payload(referenceNumber="BOOKED-2", resourceId=88)
    payload.pop("resource")
    record = booked_sync.normalize_reservation(payload)
    assert record["resourceName"] == "Grinder"
    assert record["resourceArea"] == "Metal"
    assert record["resourceToolCode"] == "GRIND1"


def test_sync_reservations_imports_and_prunes(client, monkeypatch):
    monkeypatch.setattr(booked_sync, "sync_enabled", lambda: True)
    monkeypatch.setattr(
        booked_sync,
        "fetch_booked_reservations",
        lambda _start, _end: [_booked_payload()],
    )
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    result = booked_sync.sync_reservations(now=now)
    assert result["upserted"] == 1
    imported = get_reservation_by_ref("BOOKED-1")
    assert imported is not None
    assert imported["title"] == "System Reserved"
    assert imported["source"] == "booked"

    # Re-running with an empty Booked response removes stale imported rows.
    monkeypatch.setattr(
        booked_sync, "fetch_booked_reservations", lambda _start, _end: []
    )
    result = booked_sync.sync_reservations(now=now)
    assert result["deleted"] == 1
    assert get_reservation_by_ref("BOOKED-1") is None
    assert list_reservations() == []
