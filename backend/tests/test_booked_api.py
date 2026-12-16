"""Booked Scheduler compatibility tests."""


def _login_admin(client):
    resp = client.post(
        "/auth/dev-login",
        json={"email": "admin@example.org", "name": "Admin User", "roles": "Admin"},
    )
    assert resp.status_code == 200


def _create_resource(client, name="Metal - Welder", code="WELD1", area="Metal"):
    resp = client.post(
        "/Resources/",
        json={
            "name": name,
            "statusId": 1,
            "typeId": "1",
            "scheduleId": 1,
            "customAttributes": [
                {"attributeId": 2, "attributeValue": area},
                {"attributeId": 3, "attributeValue": code},
            ],
        },
    )
    assert resp.status_code == 200
    return resp.get_json()


def test_resource_crud(client):
    resource = _create_resource(client)
    assert resource["resourceId"] > 0
    assert resource["customAttributes"] == [
        {"id": 2, "value": "Metal"},
        {"id": 3, "value": "WELD1"},
    ]

    resp = client.get("/Resources/")
    assert resp.status_code == 200
    assert resp.get_json()["resources"][0]["resourceId"] == resource["resourceId"]

    resp = client.get(f"/Resources/{resource['resourceId']}")
    assert resp.get_json()["name"] == "Metal - Welder"

    resp = client.post(
        f"/Resources/{resource['resourceId']}",
        json={"name": "Metal - TIG Welder", "statusId": 2},
    )
    assert resp.get_json()["name"] == "Metal - TIG Welder"
    assert resp.get_json()["statusId"] == 2

    resp = client.delete(f"/Resources/{resource['resourceId']}")
    assert resp.status_code == 200


def test_reservation_booked_compat(client):
    _login_admin(client)
    resource = _create_resource(client)
    start = "2026-01-10T10:00:00-05:00"
    end = "2026-01-10T12:00:00-05:00"
    resp = client.post(
        "/Reservations/",
        json={
            "resourceId": resource["resourceId"],
            "userId": 103,
            "startDateTime": start,
            "endDateTime": end,
            "title": "System Reserved",
            "description": "api.protohaven.org reservation",
        },
    )
    assert resp.status_code == 200
    created = resp.get_json()
    assert created["referenceNumber"]
    assert created["resourceId"] == resource["resourceId"]
    assert created["userId"] == 103
    assert created["userid"] == 103
    assert created["startDate"] == start
    assert created["endDate"] == end

    resp = client.get(
        "/Reservations/?startDateTime=2026-01-01T00:00:00-05:00"
        "&endDateTime=2026-02-01T00:00:00-05:00"
    )
    assert resp.status_code == 200
    reservations = resp.get_json()["reservations"]
    assert len(reservations) == 1
    assert reservations[0]["referenceNumber"] == created["referenceNumber"]

    resp = client.delete(f"/Reservations/{created['referenceNumber']}")
    assert resp.status_code == 200
    resp = client.get(
        "/Reservations/?startDateTime=2026-01-01T00:00:00-05:00"
        "&endDateTime=2026-02-01T00:00:00-05:00"
    )
    assert resp.get_json()["reservations"] == []


def test_user_storage_disabled_and_groups_derived(client):
    resp = client.post(
        "/Users/",
        json={
            "firstName": "Ada",
            "lastName": "Lovelace",
            "emailAddress": "ada@example.org",
            "userName": "ada@example.org",
            "timezone": "America/New_York",
            "password": "unused",
            "language": "en_us",
            "groups": [1],
        },
    )
    assert resp.status_code == 200
    assert resp.get_json()["errors"]

    resp = client.get("/Users/")
    assert resp.get_json()["users"] == []

    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    _create_resource(client, "Metal - Grinder", "GRIND1", "Metal")

    resp = client.post("/Groups/1/Users", json={"userIds": [103]})
    assert resp.status_code == 200
    assert resp.get_json()["users"] == []

    resp = client.get("/Groups/1")
    assert resp.status_code == 200
    assert (
        f"/Web/Services/Resources/{r1['resourceId']}" in resp.get_json()["permissions"]
    )

    resp = client.get("/Resources/Groups")
    group_names = {g["name"] for g in resp.get_json()["groups"]}
    assert "Metal" in group_names
    assert "Members" in group_names


def test_area_reservation_expands(client):
    _login_admin(client)
    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    r2 = _create_resource(client, "Metal - Grinder", "GRIND1", "Metal")
    resp = client.post(
        "/api/reservations",
        json={
            "area": "Metal",
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
            "title": "Area booking",
        },
    )
    assert resp.status_code == 200
    created = resp.get_json()["reservations"]
    assert {r["resourceId"] for r in created} == {r1["resourceId"], r2["resourceId"]}
