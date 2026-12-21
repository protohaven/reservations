from backend import auth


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


def test_non_admin_cannot_list_other_users_reservations(client):
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member", "roles": "Member"},
    )
    admin = client.post(
        "/auth/dev-login",
        json={"email": "admin@example.org", "name": "Admin", "roles": "Admin"},
    )
    assert admin.status_code == 200
    # Login as admin again after member login: dev login replaces session.
    assert client.get("/api/me").get_json()["admin"] is True
    resource = client.post(
        "/Resources/",
        json={
            "name": "Metal - Welder",
            "statusId": 1,
            "typeId": "1",
            "scheduleId": 1,
            "customAttributes": [{"attributeId": 2, "attributeValue": "Metal"}],
        },
    ).get_json()
    client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-03-01T10:00:00",
            "endDateTime": "2026-03-01T11:00:00",
            "title": "Admin booking",
        },
    )
    # Switch back to the non-admin user.
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member", "roles": "Member"},
    )
    resp = client.get("/api/reservations?mine=0")
    assert resp.status_code == 200
    assert resp.get_json()["reservations"] == []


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
