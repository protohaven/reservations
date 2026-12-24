from datetime import datetime, timedelta

from backend import auth
from backend.db import TZ


def _login(client, name, email, roles="Member"):
    resp = client.post(
        "/auth/dev-login",
        json={"email": email, "name": name, "roles": roles},
    )
    assert resp.status_code == 200


def _tomorrow_at(hour, minutes=0):
    """A business-hours slot tomorrow, inside the member lead-time window."""
    day = datetime.now(TZ) + timedelta(days=1)
    return day.replace(hour=hour, minute=minutes, second=0, microsecond=0).isoformat()


def _create_resource(client, name="Metal - Welder"):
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


def _book(client, resource, hour=10, minutes=0, **extra):
    start = _tomorrow_at(hour, minutes)
    end = (datetime.fromisoformat(start) + timedelta(hours=1)).isoformat()
    payload = {
        "resourceId": resource["resourceId"],
        "startDateTime": start,
        "endDateTime": end,
    }
    payload.update(extra)
    return client.post("/api/reservations", json=payload)


def test_me_requires_login(client):
    resp = client.get("/api/me")
    assert resp.status_code == 401


def test_dev_login_and_me(client):
    resp = client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member", "roles": "Member"},
    )
    assert resp.status_code == 200
    resp = client.get("/api/me")
    assert resp.status_code == 200
    assert resp.get_json()["user"]["email"] == "member@example.org"
    assert resp.get_json()["admin"] is False


def test_non_admin_sees_other_members_reservations_without_their_details(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _create_resource(client)
    assert _book(client, resource, 10, title="Admin booking").status_code == 200

    # Member bookings carry the owner's name as their title.
    _login(client, "Grace Hopper", "grace@example.org")
    assert _book(client, resource, 12).status_code == 200

    # A different member sees the bookings, but not who made them.
    _login(client, "Alan Turing", "alan@example.org")
    resp = client.get("/api/reservations?mine=0")
    assert resp.status_code == 200
    rows = resp.get_json()["reservations"]
    assert len(rows) == 2
    for row in rows:
        assert row["userName"] == ""
        assert row["userEmail"] == ""
        assert row["user"]["name"] == ""
        assert row["user"]["firstName"] == ""
        assert row["user"]["lastName"] == ""
        assert row["user"]["email"] == ""
        assert row["user"]["emailAddress"] == ""
        assert row["title"] == "Reservation"
        assert row["description"] == ""
        # The times, tools and owner id still let the UI plot and sort them.
        assert row["resourceId"] == resource["resourceId"]
        assert row["startDate"]
        assert row["userId"]


def test_non_admin_still_sees_their_own_details(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _create_resource(client)
    assert _book(client, resource, 10, title="Admin booking").status_code == 200

    _login(client, "Grace Hopper", "grace@example.org")
    assert _book(client, resource, 12).status_code == 200

    rows = client.get("/api/reservations?mine=0").get_json()["reservations"]
    assert len(rows) == 2
    mine = [row for row in rows if row["userName"] == "Grace Hopper"]
    assert len(mine) == 1
    assert mine[0]["title"] == "Grace Hopper"
    assert mine[0]["user"]["email"] == "grace@example.org"
    # The other member's booking is listed, with their details hidden.
    other = [row for row in rows if row is not mine[0]]
    assert len(other) == 1
    assert other[0]["userName"] == ""
    assert other[0]["title"] == "Reservation"

    # Asking for only your own bookings narrows the list to them.
    own_rows = client.get("/api/reservations?mine=1").get_json()["reservations"]
    assert [row["userName"] for row in own_rows] == ["Grace Hopper"]


def test_admin_sees_every_owner_detail(client):
    _login(client, "Admin", "admin@example.org", roles="Admin")
    resource = _create_resource(client)
    assert _book(client, resource, 10, title="Admin booking").status_code == 200

    _login(client, "Grace Hopper", "grace@example.org")
    assert _book(client, resource, 12).status_code == 200

    _login(client, "Admin", "admin@example.org", roles="Admin")
    rows = client.get("/api/reservations?mine=0").get_json()["reservations"]
    assert sorted(row["userName"] for row in rows) == ["Admin", "Grace Hopper"]
    assert sorted(row["title"] for row in rows) == ["Admin booking", "Grace Hopper"]


def test_logout_returns_configured_redirect_target(client):
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member", "roles": "Member"},
    )
    resp = client.post("/auth/logout")
    assert resp.status_code == 200
    assert resp.get_json()["redirect"] == "http://protohaven.org"
    assert client.get("/api/me").status_code == 401


def test_root_redirects_anonymous_visitors_to_oidc_in_production(client, monkeypatch):
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member", "roles": "Member"},
    )
    monkeypatch.setattr(auth, "dev_mode", lambda: False)
    monkeypatch.setattr(auth, "oidc_enabled", lambda: True)

    # Signed in: the app itself is served.
    assert client.get("/").status_code == 200
    assert client.get("/index.html").status_code == 200

    client.post("/auth/logout")
    for path in ("/", "/index.html"):
        resp = client.get(path)
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/auth/login")


def test_root_still_renders_dev_login_when_dev_mode(client):
    resp = client.get("/")
    assert resp.status_code == 200


def test_config_exposes_tools_table_link(client):
    data = client.get("/api/config").get_json()
    assert data["resourceAdminUrl"] == "https://airtable.com/"


def test_config_reports_booked_sync_state(client, monkeypatch):
    monkeypatch.setattr(auth, "sync_enabled", lambda: True)
    monkeypatch.setattr(auth, "push_enabled", lambda: False)
    monkeypatch.setattr(auth, "sync_interval_seconds", lambda: 900)
    monkeypatch.setattr(auth, "next_sync_at", lambda: "2026-02-01T10:30:00+00:00")
    data = client.get("/api/config").get_json()
    assert data["bookedSync"] == {
        "enabled": True,
        "pushEnabled": False,
        "intervalSeconds": 900,
        "nextSyncAt": "2026-02-01T10:30:00+00:00",
    }


def test_config_omits_booked_link_when_unconfigured(client, monkeypatch):
    def unconfigured():
        raise RuntimeError("no booked/sync/base_url")

    monkeypatch.setattr(auth, "reservation_url_template", unconfigured)
    data = client.get("/api/config").get_json()
    assert data["bookedReservationUrl"] is None


def test_config_exposes_booked_reservation_link(client, monkeypatch):
    monkeypatch.setattr(
        auth,
        "reservation_url_template",
        lambda: "https://booked.example.org/Web/reservation/?referenceNumber={reference}",
    )
    data = client.get("/api/config").get_json()
    assert (
        data["bookedReservationUrl"]
        == "https://booked.example.org/Web/reservation/?referenceNumber={reference}"
    )
