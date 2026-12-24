"""Tests for polling reservations from an external Booked API."""

# pylint: disable=unused-argument

from datetime import datetime, timezone

import pytest

from backend import booked_sync
from backend.db import get_reservation_by_ref, list_reservations
from backend.resource_cache import cache as resource_cache


@pytest.fixture(autouse=True)
def clear_booked_users(monkeypatch):
    """Keep the process-wide Booked user name cache isolated per test."""
    monkeypatch.setattr(booked_sync, "_user_cache", {"names": {}, "refreshed_at": None})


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


def test_next_sync_at_reports_iso_timestamp(monkeypatch):
    monkeypatch.setattr(booked_sync, "_next_sync_at", None)
    assert booked_sync.next_sync_at() is None
    booked_sync.set_next_sync_at(
        datetime(2026, 2, 1, 10, 30, tzinfo=timezone.utc).timestamp()
    )
    assert booked_sync.next_sync_at() == "2026-02-01T10:30:00+00:00"


def _fake_config(values):
    return lambda path, default=None: values.get(path, default)


def test_reservation_url_template_derives_web_root_from_sync_base(monkeypatch):
    values = {"booked/sync/base_url": "https://scheduler.example.org/Web/Services/"}
    monkeypatch.setattr(booked_sync, "get_config", _fake_config(values))
    assert booked_sync.reservation_url_template() == (
        "https://scheduler.example.org/Web/reservation/?referenceNumber={reference}"
    )


def test_reservation_url_template_honours_configured_url(monkeypatch):
    values = {
        "booked/reservation_url": "https://example.org/r/{reference}",
        "booked/sync/base_url": "https://scheduler.example.org/Web/Services/",
    }
    monkeypatch.setattr(booked_sync, "get_config", _fake_config(values))
    assert booked_sync.reservation_url_template() == "https://example.org/r/{reference}"


def test_reservation_url_template_requires_a_configured_web_root(monkeypatch):
    monkeypatch.setattr(booked_sync, "get_config", _fake_config({}))
    with pytest.raises(RuntimeError):
        booked_sync.reservation_url_template()
    # A base URL that is not under /Web/ cannot tell us where the UI lives.
    values = {"booked/sync/base_url": "https://scheduler.example.org/api/"}
    monkeypatch.setattr(booked_sync, "get_config", _fake_config(values))
    with pytest.raises(RuntimeError):
        booked_sync.reservation_url_template()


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


class _FakeResponse:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("raise_for_status should not be reached for 404")


def test_normalize_reservation_resolves_owner_name_from_booked_users(
    client, monkeypatch
):
    # Booked's reservation payload carries only a userId for other members.
    payload = _booked_payload(referenceNumber="BOOKED-3", userId=81)
    payload.pop("userName")
    payload.pop("userEmail")
    assert booked_sync.normalize_reservation(payload)["userName"] == "User 81"

    monkeypatch.setattr(
        booked_sync,
        "_user_cache",
        {"names": {"81": "Ada Lovelace"}, "refreshed_at": None},
    )
    record = booked_sync.normalize_reservation(payload)
    assert record["userName"] == "Ada Lovelace"
    # The email stays empty: filling it would start mailing synced members.
    assert record["userEmail"] == ""


def test_sync_reservations_names_owners_from_booked_users(client, monkeypatch):
    monkeypatch.setattr(booked_sync, "sync_enabled", lambda: True)
    payload = _booked_payload(referenceNumber="BOOKED-4", userId=81)
    payload.pop("userName")
    payload.pop("userEmail")
    monkeypatch.setattr(
        booked_sync, "fetch_booked_reservations", lambda _start, _end: [payload]
    )
    monkeypatch.setattr(
        booked_sync,
        "fetch_booked_users",
        lambda: [
            {
                "id": 81,
                "firstName": "Grace",
                "lastName": "Hopper",
                "emailAddress": "grace@example.org",
            }
        ],
    )
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    result = booked_sync.sync_reservations(now=now)
    assert result["upserted"] == 1
    imported = get_reservation_by_ref("BOOKED-4")
    assert imported is not None
    assert imported["userName"] == "Grace Hopper"
    assert imported["user"]["name"] == "Grace Hopper"


def test_sync_survives_a_failing_user_lookup(client, monkeypatch):
    monkeypatch.setattr(booked_sync, "sync_enabled", lambda: True)
    payload = _booked_payload(referenceNumber="BOOKED-5", userId=81)
    payload.pop("userName")
    payload.pop("userEmail")
    monkeypatch.setattr(
        booked_sync, "fetch_booked_reservations", lambda _start, _end: [payload]
    )

    def boom():
        raise RuntimeError("Booked API returned 403 for Users/")

    monkeypatch.setattr(booked_sync, "fetch_booked_users", boom)
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    result = booked_sync.sync_reservations(now=now)
    assert result["upserted"] == 1
    imported = get_reservation_by_ref("BOOKED-5")
    assert imported is not None
    assert imported["userName"] == "User 81"


def test_fetch_reports_helpful_error_on_404(client, monkeypatch):
    monkeypatch.setattr(
        booked_sync,
        "sync_base_url",
        lambda: "https://reserve.protohaven.org/Web/Services/",
    )
    captured = {}

    def fake_get(url, **_kwargs):
        captured["url"] = url
        return _FakeResponse(404)

    monkeypatch.setattr(booked_sync.requests, "get", fake_get)
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    try:
        booked_sync.fetch_booked_reservations(now, now)
    except RuntimeError as exc:
        assert "booked/sync/base_url" in str(exc)
        assert "/Web/Services/" in str(exc)
    else:  # pragma: no cover - assertion failure path
        raise AssertionError("expected RuntimeError")
    assert (
        captured["url"] == "https://reserve.protohaven.org/Web/Services/Reservations/"
    )


def test_fetch_reports_helpful_error_on_non_json(client, monkeypatch):
    monkeypatch.setattr(
        booked_sync,
        "sync_base_url",
        lambda: "https://reserve.protohaven.org/Web/Services/",
    )
    monkeypatch.setattr(
        booked_sync.requests,
        "get",
        lambda *_a, **_k: _FakeResponse(
            200, text="Please update your service calls to use a base url"
        ),
    )
    now = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
    try:
        booked_sync.fetch_booked_reservations(now, now)
    except RuntimeError as exc:
        assert "did not return JSON" in str(exc)
        assert "Please update your service calls" in str(exc)
    else:  # pragma: no cover - assertion failure path
        raise AssertionError("expected RuntimeError")
