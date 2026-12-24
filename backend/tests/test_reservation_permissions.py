"""Who may edit or cancel somebody else's reservation."""

from datetime import datetime, timedelta

from backend import booked_sync, config
from backend.db import TZ


def _login(client, name, email, roles="Member"):
    resp = client.post(
        "/auth/dev-login",
        json={"email": email, "name": name, "roles": roles},
    )
    assert resp.status_code == 200
    return resp.get_json()["userId"]


def _slot():
    day = datetime.now(TZ) + timedelta(days=1)
    start = day.replace(hour=10, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=1)
    return start, end


def _resource(client, name="Metal - Welder"):
    return client.post(
        "/Resources/",
        json={
            "name": name,
            "statusId": 1,
            "typeId": "1",
            "scheduleId": 1,
            "customAttributes": [{"attributeId": 2, "attributeValue": "Metal"}],
        },
    ).get_json()


def _book_as_owner(client, resource):
    """Grace books one hour tomorrow; returns the reservation's reference."""
    _login(client, "Grace Hopper", "grace@example.org")
    start, end = _slot()
    resp = client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
        },
    )
    assert resp.status_code == 200
    return resp.get_json()["reservations"][0]["referenceNumber"]


def _edit(client, reference, resource, hour=14):
    day = datetime.now(TZ) + timedelta(days=1)
    start = day.replace(hour=hour, minute=0, second=0, microsecond=0)
    end = start + timedelta(hours=1)
    return client.patch(
        f"/api/reservations/{reference}",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": start.isoformat(),
            "endDateTime": end.isoformat(),
        },
    )


def _set_admin_roles(monkeypatch, roles):
    """Re-point ``auth/admin_roles`` at ``roles`` for one test."""
    original = config.get_config

    def patched(path=None, default=None):
        if path == "auth/admin_roles":
            return roles
        if path == "auth/api_server_role":
            return ""
        return original(path, default)

    monkeypatch.setattr("backend.auth.get_config", patched)


def test_owner_can_edit_own_reservation(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    reference = _book_as_owner(client, resource)
    _login(client, "Grace Hopper", "grace@example.org")
    assert _edit(client, reference, resource).status_code == 200


def test_plain_member_cannot_edit_another_users_reservation(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    reference = _book_as_owner(client, resource)
    _login(client, "Alan Turing", "alan@example.org", roles="Member")
    resp = _edit(client, reference, resource)
    assert resp.status_code == 403
    assert "own reservations" in resp.get_json()["error"]
    # The booking really is untouched.
    _login(client, "Admin", "admin@example.org", roles="Admin")
    rows = client.get("/api/reservations?mine=0").get_json()["reservations"]
    assert len(rows) == 1
    assert rows[0]["userEmail"] == "grace@example.org"
    assert datetime.fromisoformat(rows[0]["startDate"]).hour == 10


def test_admin_can_edit_another_users_reservation(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    reference = _book_as_owner(client, resource)
    _login(client, "Admin", "admin@example.org", roles="Admin")
    assert _edit(client, reference, resource).status_code == 200


def test_lead_and_staff_cannot_edit_others_unless_configured(client, monkeypatch):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    reference = _book_as_owner(client, resource)
    # Default config only lists Admin, so neither role grants cross-user edits.
    for email, role in (("lead@example.org", "Lead"), ("staff@example.org", "Staff")):
        _login(client, role, email, roles=role)
        assert _edit(client, reference, resource).status_code == 403
    # Adding them to auth/admin_roles is what turns cross-user edits on.
    _set_admin_roles(monkeypatch, "Admin,Lead,Staff")
    for email, role in (("lead@example.org", "Lead"), ("staff@example.org", "Staff")):
        _login(client, role, email, roles=role)
        assert _edit(client, reference, resource).status_code == 200


def test_owner_can_edit_a_booked_import_that_carries_a_booked_user_id(
    client, monkeypatch
):
    """Imported bookings hold Booked's user id, so ownership falls back to email."""
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    start, end = _slot()
    now = start - timedelta(days=1)
    monkeypatch.setattr(booked_sync, "sync_enabled", lambda: True)
    monkeypatch.setattr(
        booked_sync,
        "fetch_booked_reservations",
        lambda _start, _end: [
            {
                "referenceNumber": "BOOKED-4321",
                # Booked's own user id, nothing like the OIDC subject.
                "userId": 4321,
                "userid": 4321,
                "userEmail": "grace@example.org",
                "userName": "Grace Hopper",
                "title": "Grace Hopper",
                "description": "",
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
                "resource": resource,
            }
        ],
    )
    assert booked_sync.sync_reservations(now=now)["upserted"] == 1

    # Somebody else still cannot touch it.
    _login(client, "Alan Turing", "alan@example.org", roles="Member")
    assert _edit(client, "BOOKED-4321", resource).status_code == 403

    # The owner can, by email match, despite the foreign user id.
    _login(client, "Grace Hopper", "grace@example.org")
    assert _edit(client, "BOOKED-4321", resource).status_code == 200


def test_plain_member_cannot_cancel_another_users_reservation(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _resource(client)
    reference = _book_as_owner(client, resource)
    _login(client, "Alan Turing", "alan@example.org", roles="Member")
    assert client.delete(f"/api/reservations/{reference}").status_code == 403
    _login(client, "Admin", "admin@example.org", roles="Admin")
    assert len(client.get("/api/reservations?mine=0").get_json()["reservations"]) == 1
    assert client.delete(f"/api/reservations/{reference}").status_code == 200
