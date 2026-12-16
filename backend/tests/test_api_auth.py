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
