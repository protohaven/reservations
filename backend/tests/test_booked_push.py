"""Tests for pushing local reservation changes out to a Booked API."""

# pylint: disable=unused-argument,redefined-outer-name

from datetime import datetime, timedelta

import pytest

from backend import booked_sync
from backend.db import (
    TZ,
    get_reservation_by_ref,
    list_booked_changes,
    list_reservations,
)

BOOKED_BASE = "https://booked.example/Web/Services/"


def _login(client, email="member@example.org", name="Ada Lovelace", roles="Member"):
    resp = client.post(
        "/auth/dev-login",
        json={"email": email, "name": name, "roles": roles},
    )
    assert resp.status_code == 200


def _resource(client, name="Metal - Welder"):
    resp = client.post(
        "/Resources/",
        json={
            "name": name,
            "statusId": 1,
            "typeId": "1",
            "scheduleId": 1,
            "customAttributes": [{"attributeId": 2, "attributeValue": "Metal"}],
        },
    )
    assert resp.status_code == 200
    return resp.get_json()


def _slot(days=1, hour=10, hours=1):
    day = datetime.now(TZ) + timedelta(days=days)
    start = day.replace(hour=hour, minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=hours)


def _book(client, resource, start, end, resource_ids=None, **extra):
    payload = {
        "startDateTime": start.isoformat(),
        "endDateTime": end.isoformat(),
    }
    if resource_ids:
        payload["resourceIds"] = resource_ids
    else:
        payload["resourceId"] = resource["resourceId"]
    payload.update(extra)
    return client.post("/api/reservations", json=payload)


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


BOOKED_USERS = [
    {
        "id": 42,
        "firstName": "Ada",
        "lastName": "Lovelace",
        "emailAddress": "member@example.org",
    }
]


@pytest.fixture()
def booked_stub(monkeypatch):
    """Point the outbound mirror at a fake Booked API and record its calls."""
    calls: dict[str, list[dict[str, object]]] = {"post": [], "delete": []}
    state: dict[str, object] = {
        # Booked assigns its own (random hex) reference, never ours. Pinning
        # ``remote_reference`` forces one; otherwise each create gets a fresh
        # one, the way Booked behaves.
        "remote_reference": None,
        "return_reference": True,
        "post_fails": False,
        "users": list(BOOKED_USERS),
        "reservations": [],
    }
    minted = {"n": 0}

    monkeypatch.setattr(booked_sync, "sync_enabled", lambda: True)
    monkeypatch.setattr(booked_sync, "sync_base_url", lambda: BOOKED_BASE)
    monkeypatch.setattr(
        booked_sync,
        "_user_cache",
        {"names": {}, "ids_by_email": {}, "refreshed_at": None, "loaded": False},
    )
    monkeypatch.setattr(booked_sync, "fetch_booked_users", lambda: state["users"])
    monkeypatch.setattr(
        booked_sync,
        "fetch_booked_reservations",
        lambda _start, _end: state["reservations"],
    )

    def fake_post(url, **kwargs):
        calls["post"].append({"url": url, **kwargs})
        if state["post_fails"]:
            raise RuntimeError("Booked is down")
        response: dict[str, object] = {"message": "The reservation was created"}
        if state["return_reference"]:
            pinned = str(state["remote_reference"] or "")
            if not pinned:
                minted["n"] += 1
                pinned = f"BOOKED-{minted['n']}"
            response["referenceNumber"] = pinned
        return _FakeResponse(200, response)

    def fake_delete(url, **kwargs):
        calls["delete"].append({"url": url, **kwargs})
        return _FakeResponse(200, {"message": "Reservation deleted"})

    monkeypatch.setattr(booked_sync.requests, "post", fake_post)
    monkeypatch.setattr(booked_sync.requests, "delete", fake_delete)
    return calls, state


def test_local_creation_is_pushed_to_booked(client, booked_stub):
    calls, state = booked_stub
    state["remote_reference"] = "BOOKED-77"
    _login(client)
    resource = _resource(client)
    start, end = _slot()

    resp = _book(client, resource, start, end, title="Ada Lovelace")
    assert resp.status_code == 200
    created = resp.get_json()["reservations"][0]

    assert len(calls["post"]) == 1
    sent = calls["post"][0]
    assert sent["url"] == f"{BOOKED_BASE}Reservations/"
    assert sent["headers"]["X-Booked-ApiId"]
    payload = sent["json"]
    assert payload["referenceNumber"] == created["referenceNumber"]
    assert payload["resourceId"] == resource["resourceId"]
    # Booked only understands its own user ids: the owner is resolved by email
    # rather than passing our local (OIDC) user id through.
    assert payload["userId"] == 42
    assert created["userId"] != 42
    assert payload["userEmail"] == "member@example.org"
    assert payload["userName"] == "Ada Lovelace"
    assert payload["startDateTime"] == created["startDate"]
    assert payload["endDateTime"] == created["endDate"]
    assert payload["title"] == "Ada Lovelace"

    # The reference Booked assigned is recorded for later edits/deletions.
    stored = get_reservation_by_ref(created["referenceNumber"])
    assert stored["bookedReference"] == "BOOKED-77"
    assert list_booked_changes() == []


def test_local_deletion_deletes_the_booked_reservation(client, booked_stub):
    calls, state = booked_stub
    state["remote_reference"] = "BOOKED-77"
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    created = _book(client, resource, start, end).get_json()["reservations"][0]

    calls["delete"].clear()
    resp = client.delete(f"/api/reservations/{created['referenceNumber']}")
    assert resp.status_code == 200
    assert [call["url"] for call in calls["delete"]] == [
        f"{BOOKED_BASE}Reservations/BOOKED-77"
    ]
    assert get_reservation_by_ref(created["referenceNumber"]) is None


def test_local_edit_replaces_the_booked_reservation(client, booked_stub):
    calls, _state = booked_stub
    _login(client)
    resource_a = _resource(client, "Metal - Welder")
    resource_b = _resource(client, "Metal - Grinder")
    start, end = _slot()
    created = _book(
        client,
        resource_a,
        start,
        end,
        resource_ids=[resource_a["resourceId"], resource_b["resourceId"]],
    ).get_json()["reservations"]
    first = created[0]
    second = created[1]
    # Booked gave each tool of the booking its own reference.
    first_remote = get_reservation_by_ref(first["referenceNumber"])["bookedReference"]
    second_remote = get_reservation_by_ref(second["referenceNumber"])["bookedReference"]
    assert first_remote != first["referenceNumber"]
    assert second_remote != second["referenceNumber"]
    assert first_remote != second_remote
    calls["post"].clear()
    calls["delete"].clear()

    new_start, new_end = _slot(hour=12, hours=2)
    resp = client.patch(
        f"/api/reservations/{first['referenceNumber']}",
        json={
            "resourceIds": [resource_a["resourceId"]],
            "startDateTime": new_start.isoformat(),
            "endDateTime": new_end.isoformat(),
        },
    )
    assert resp.status_code == 200

    # The tool dropped from the booking is removed remotely (by the reference
    # Booked assigned it, not by ours); the survivor is replaced with its new
    # time.
    assert f"{BOOKED_BASE}Reservations/{second_remote}" in [
        call["url"] for call in calls["delete"]
    ]
    assert f"{BOOKED_BASE}Reservations/{first_remote}" in [
        call["url"] for call in calls["delete"]
    ]
    assert [call["json"]["startDateTime"] for call in calls["post"]] == [
        new_start.isoformat()
    ]


def test_failed_push_stays_queued_and_retries(client, booked_stub):
    calls, state = booked_stub
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    state["post_fails"] = True

    resp = _book(client, resource, start, end)
    assert resp.status_code == 200
    created = resp.get_json()["reservations"][0]
    queued = list_booked_changes()
    assert [entry["reference_number"] for entry in queued] == [
        created["referenceNumber"]
    ]
    assert queued[0]["action"] == "upsert"

    # The failed push is visible on the reservation so the editor can show a
    # "Pending sync" note with what went wrong.
    stored = get_reservation_by_ref(created["referenceNumber"])
    assert stored["bookedReference"] is None
    assert stored["bookedSync"]["action"] == "upsert"
    assert stored["bookedSync"]["attempts"] == 1
    assert stored["bookedSync"]["lastError"] == "Booked is down"
    listed = client.get(
        "/api/reservations",
        query_string={
            "start": start.isoformat(),
            "end": end.isoformat(),
            "mine": "0",
        },
    ).get_json()["reservations"]
    assert listed[0]["bookedSync"]["attempts"] == 1

    # Booked comes back: the next push attempt clears the outbox.
    state["post_fails"] = False
    state["remote_reference"] = "BOOKED-88"
    calls["post"].clear()
    result = booked_sync.flush_outbox()
    assert result == {"pushed": 1, "failed": 0}
    assert list_booked_changes() == []
    stored = get_reservation_by_ref(created["referenceNumber"])
    assert stored["bookedReference"] == "BOOKED-88"
    assert stored["bookedSync"] is None
    assert calls["post"][0]["json"]["referenceNumber"] == created["referenceNumber"]


def test_sync_retries_queued_changes(client, booked_stub, monkeypatch):
    _calls, state = booked_stub
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    state["post_fails"] = True
    created = _book(client, resource, start, end).get_json()["reservations"][0]
    assert len(list_booked_changes()) == 1

    state["post_fails"] = False
    monkeypatch.setattr(
        booked_sync, "fetch_booked_reservations", lambda _start, _end: []
    )
    state["remote_reference"] = "BOOKED-88"
    result = booked_sync.sync_reservations(now=start)
    assert result["pushed"] == 1
    assert list_booked_changes() == []
    stored = get_reservation_by_ref(created["referenceNumber"])
    assert stored["bookedReference"] == "BOOKED-88"


def test_deleting_a_never_pushed_reservation_skips_booked(client, booked_stub):
    calls, _state = booked_stub
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    # Booked is unreachable, so the creation is queued rather than pushed.
    _calls, state = booked_stub
    state["post_fails"] = True
    created = _book(client, resource, start, end).get_json()["reservations"][0]
    calls["delete"].clear()

    resp = client.delete(f"/api/reservations/{created['referenceNumber']}")
    assert resp.status_code == 200
    assert calls["delete"] == []
    # The queued create is replaced by the delete, which then has nothing to do.
    assert list_booked_changes() == []


def test_pull_uses_booked_reference_instead_of_duplicating(
    client, booked_stub, monkeypatch
):
    _calls, state = booked_stub
    state["remote_reference"] = "BOOKED-77"
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    created = _book(client, resource, start, end).get_json()["reservations"][0]

    # Booked returns the pushed booking under its own reference number, with a
    # time/title edited on the Booked side.
    moved = end
    payload = {
        "referenceNumber": "BOOKED-77",
        "resourceId": resource["resourceId"],
        "userId": created["userId"],
        "userEmail": "member@example.org",
        "userName": "Ada Lovelace",
        "title": "Moved in Booked",
        "description": "",
        "startDate": moved.isoformat(),
        "endDate": (moved + timedelta(hours=1)).isoformat(),
    }
    state["reservations"] = [payload]
    # The sync window is centred on the booking's new time so it is imported.
    result = booked_sync.sync_reservations(now=end)
    assert result["upserted"] == 1

    rows = list_reservations()
    assert len(rows) == 1
    assert rows[0]["referenceNumber"] == created["referenceNumber"]
    assert rows[0]["title"] == "Moved in Booked"
    assert rows[0]["bookedReference"] == "BOOKED-77"


def test_booked_api_requests_are_not_echoed_back(client, booked_stub, monkeypatch):
    _calls, _state = booked_stub
    resource = _resource(client)
    start, end = _slot()
    monkeypatch.setattr(
        booked_sync.requests,
        "post",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("must not push")),
    )

    resp = client.post(
        "/Reservations/",
        json={
            "referenceNumber": "PEER-1",
            "resourceId": resource["resourceId"],
            "userId": 103,
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
        },
    )
    assert resp.status_code == 200
    assert resp.get_json()["referenceNumber"] == "PEER-1"

    # Re-sending the same reference is idempotent, not a duplicate booking.
    again = client.post(
        "/Reservations/",
        json={
            "referenceNumber": "PEER-1",
            "resourceId": resource["resourceId"],
            "userId": 103,
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
        },
    )
    assert again.status_code == 200
    assert len(list_reservations()) == 1


def test_push_keeps_going_when_booked_returns_no_reference(client, booked_stub):
    """A create Booked never names stays queued instead of faking a link."""
    _calls, state = booked_stub
    state["return_reference"] = False
    _login(client)
    resource = _resource(client)
    start, end = _slot()

    created = _book(client, resource, start, end).get_json()["reservations"][0]
    stored = get_reservation_by_ref(created["referenceNumber"])
    # Our own R-prefixed reference must never be passed off as Booked's, or
    # the UI links at a reservation Booked does not have.
    assert stored["bookedReference"] is None
    queued = list_booked_changes()
    assert [entry["reference_number"] for entry in queued] == [
        created["referenceNumber"]
    ]
    assert "no reference" in queued[0]["last_error"]


def test_push_adopts_the_booking_booked_already_holds(client, booked_stub):
    """A booking Booked made earlier is linked, not booked a second time."""
    calls, state = booked_stub
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    # Booked already has this booking (e.g. from a push whose reply was lost),
    # under its own reference.
    state["reservations"] = [
        {
            "referenceNumber": "39AC409E",
            "resourceId": resource["resourceId"],
            "userId": 42,
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
        }
    ]

    created = _book(client, resource, start, end).get_json()["reservations"][0]
    assert calls["post"] == []
    stored = get_reservation_by_ref(created["referenceNumber"])
    assert stored["bookedReference"] == "39AC409E"
    assert list_booked_changes() == []


def test_push_without_a_booked_account_lets_booked_pick_the_owner(client, booked_stub):
    """An unknown member is filed under the API user, not under a wrong id."""
    calls, state = booked_stub
    state["users"] = []
    _login(client)
    resource = _resource(client)
    start, end = _slot()

    _book(client, resource, start, end, title="Ada Lovelace")
    sent = calls["post"][0]["json"]
    assert "userId" not in sent
    assert sent["userEmail"] == "member@example.org"


def test_a_repaired_reservation_is_pushed_from_its_current_record(client, booked_stub):
    """A link dropped at startup is repaired by really booking it in Booked."""
    from backend import db as db_module

    calls, _state = booked_stub
    _login(client)
    resource = _resource(client)
    start, end = _slot()
    with db_module.db() as conn:
        conn.execute(
            "INSERT INTO reservations(reference_number, user_id, user_email, "
            "user_name, user_roles, resource_id, resource_name, resource_area, "
            "resource_tool_code, resource_custom_attributes, title, description, "
            "start_time, end_time, created_at, updated_at, source, booked_reference) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "R00052572",
                "dev:ada",
                "member@example.org",
                "Ada Lovelace",
                "[]",
                resource["resourceId"],
                resource["name"],
                "Metal",
                "",
                "[]",
                "Ada Lovelace",
                "",
                start.isoformat(),
                end.isoformat(),
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
                "booked",
                "R00052572",
            ),
        )

    db_module.init_db()
    booked_sync.flush_outbox()

    assert len(calls["post"]) == 1
    sent = calls["post"][0]["json"]
    assert sent["startDateTime"] == start.isoformat()
    assert sent["title"] == "Ada Lovelace"
    assert sent["userId"] == 42
    stored = get_reservation_by_ref("R00052572")
    assert stored["bookedReference"].startswith("BOOKED-")
    assert stored["source"] == "local"
    assert list_booked_changes() == []
