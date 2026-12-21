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
            "imageUrl": "https://example.com/tool.jpg",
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
    assert resource["imageUrl"] == "https://example.com/tool.jpg"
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


def test_groups_derived_from_resources(client):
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


def test_area_reservation_excludes_unavailable_tools(client):
    _login_admin(client)
    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    r2 = _create_resource(client, "Metal - Red Tool", "RED1", "Metal")
    # Mark the second resource red/unavailable.
    client.post(
        f"/Resources/{r2['resourceId']}",
        json={"name": "Metal - Red Tool", "statusId": 2},
    )
    resp = client.post(
        "/api/reservations",
        json={
            "area": "Metal",
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    )
    assert resp.status_code == 200
    created = resp.get_json()["reservations"]
    assert {r["resourceId"] for r in created} == {r1["resourceId"]}


def test_non_admin_reservation_title_defaults_to_name(client):
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member User", "roles": "Member"},
    )
    resource = _create_resource(client)
    resp = client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
            "title": "Should be ignored",
            "description": "Also ignored",
        },
    )
    assert resp.status_code == 200
    created = resp.get_json()["reservations"][0]
    assert created["title"] == "Member User"
    assert created["description"] == ""


def test_limits_endpoint_returns_weekly_hour_summary(client):
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member User", "roles": "Member"},
    )
    resp = client.get("/api/limits")
    assert resp.status_code == 200
    limits = resp.get_json()["limits"]
    assert limits["maxHoursPerWeek"] == 40.0
    assert limits["remainingHoursThisWeek"] is not None
    assert limits["usedHoursThisWeek"] >= 0


def test_owner_can_edit_own_reservation(client):
    client.post(
        "/auth/dev-login",
        json={"email": "owner@example.org", "name": "Owner User", "roles": "Member"},
    )
    resource = _create_resource(client)
    resp = client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    )
    ref = resp.get_json()["reservations"][0]["referenceNumber"]
    resp = client.patch(
        f"/api/reservations/{ref}",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T11:00:00",
            "endDateTime": "2026-02-01T12:00:00",
        },
    )
    assert resp.status_code == 200
    assert "T11:00:00" in resp.get_json()["reservation"]["startDate"]


def test_non_owner_cannot_edit_reservation(client):
    client.post(
        "/auth/dev-login",
        json={"email": "owner@example.org", "name": "Owner User", "roles": "Member"},
    )
    resource = _create_resource(client)
    ref = client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    ).get_json()["reservations"][0]["referenceNumber"]

    client.post("/auth/logout")
    client.post(
        "/auth/dev-login",
        json={"email": "other@example.org", "name": "Other User", "roles": "Member"},
    )
    resp = client.patch(
        f"/api/reservations/{ref}",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T12:00:00",
            "endDateTime": "2026-02-01T13:00:00",
        },
    )
    assert resp.status_code == 403


def test_off_hours_reservation_does_not_count_against_duration_limit(client):
    client.post(
        "/auth/dev-login",
        json={"email": "night@example.org", "name": "Night User", "roles": "Member"},
    )
    resource = _create_resource(client)
    resp = client.post(
        "/api/reservations",
        json={
            "resourceId": resource["resourceId"],
            "startDateTime": "2026-02-01T22:00:00",
            "endDateTime": "2026-02-02T02:00:00",
        },
    )
    assert resp.status_code == 200
    assert resp.get_json()["reservations"][0]["resourceId"] == resource["resourceId"]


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


def _book_two_tools(client):
    _login_admin(client)
    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    r2 = _create_resource(client, "Metal - Grinder", "GRIND1", "Metal")
    resp = client.post(
        "/api/reservations",
        json={
            "resourceIds": [r1["resourceId"], r2["resourceId"]],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
            "title": "Shop time",
        },
    )
    assert resp.status_code == 200
    return r1, r2, resp.get_json()["reservations"]


def test_editing_a_record_updates_every_record_of_the_booking(client):
    _, _, created = _book_two_tools(client)
    primary = created[0]["referenceNumber"]
    resp = client.patch(
        f"/api/reservations/{primary}",
        json={
            "resourceIds": [r["resourceId"] for r in created],
            "startDateTime": "2026-02-01T12:00:00",
            "endDateTime": "2026-02-01T13:00:00",
            "title": "Moved shop time",
        },
    )
    assert resp.status_code == 200
    reservations = resp.get_json()["reservations"]
    assert len(reservations) == 2
    for reservation in reservations:
        assert "T12:00:00" in reservation["startDate"]
        assert "T13:00:00" in reservation["endDate"]
        assert reservation["title"] == "Moved shop time"


def test_editing_a_booking_adds_and_removes_tools(client):
    _login_admin(client)
    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    r2 = _create_resource(client, "Metal - Grinder", "GRIND1", "Metal")
    r3 = _create_resource(client, "Metal - Lathe", "LATHE1", "Metal")
    created = client.post(
        "/api/reservations",
        json={
            "resourceIds": [r1["resourceId"], r2["resourceId"]],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    ).get_json()["reservations"]
    primary = created[0]["referenceNumber"]

    resp = client.patch(
        f"/api/reservations/{primary}",
        json={
            "resourceIds": [r2["resourceId"], r3["resourceId"]],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    )
    assert resp.status_code == 200
    updated = resp.get_json()["reservations"]
    assert {r["resourceId"] for r in updated} == {
        r2["resourceId"],
        r3["resourceId"],
    }
    listed = client.get(
        "/api/reservations?start=2026-02-01T00:00:00&end=2026-02-01T23:59:59"
    ).get_json()["reservations"]
    assert {r["resourceId"] for r in listed} == {r2["resourceId"], r3["resourceId"]}


def test_editing_a_booking_is_rolled_back_when_a_tool_is_busy(client):
    _login_admin(client)
    r1 = _create_resource(client, "Metal - Welder", "WELD1", "Metal")
    r2 = _create_resource(client, "Metal - Grinder", "GRIND1", "Metal")
    created = client.post(
        "/api/reservations",
        json={
            "resourceId": r1["resourceId"],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    ).get_json()["reservations"]
    primary = created[0]["referenceNumber"]

    client.post("/auth/logout")
    client.post(
        "/auth/dev-login",
        json={"email": "member@example.org", "name": "Member User", "roles": "Member"},
    )
    other = client.post(
        "/api/reservations",
        json={
            "resourceId": r2["resourceId"],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    ).get_json()["reservations"][0]

    client.post("/auth/logout")
    _login_admin(client)
    resp = client.patch(
        f"/api/reservations/{primary}",
        json={
            "resourceIds": [r1["resourceId"], r2["resourceId"]],
            "startDateTime": "2026-02-01T10:00:00",
            "endDateTime": "2026-02-01T11:00:00",
        },
    )
    assert resp.status_code == 400
    listed = client.get(
        "/api/reservations?mine=0&start=2026-02-01T00:00:00&end=2026-02-01T23:59:59"
    ).get_json()["reservations"]
    by_ref = {r["referenceNumber"]: r for r in listed}
    # The failed edit changed nothing: the admin's booking and the other
    # member's conflicting reservation are both untouched.
    assert set(by_ref) == {primary, other["referenceNumber"]}
    assert by_ref[primary]["resourceId"] == r1["resourceId"]
    assert by_ref[other["referenceNumber"]]["resourceId"] == r2["resourceId"]


def test_editing_keeps_a_booked_tool_that_has_since_gone_red(client):
    from backend.resource_cache import cache as resource_cache

    r1, r2, created = _book_two_tools(client)
    resource = resource_cache.get_resource(r1["resourceId"])
    resource_cache.upsert_resource({**resource, "statusId": 2})

    resp = client.patch(
        f"/api/reservations/{created[0]['referenceNumber']}",
        json={
            "resourceIds": [r1["resourceId"], r2["resourceId"]],
            "startDateTime": "2026-02-01T12:00:00",
            "endDateTime": "2026-02-01T13:00:00",
            "title": "Shop time",
        },
    )
    assert resp.status_code == 200
    assert {r["resourceId"] for r in resp.get_json()["reservations"]} == {
        r1["resourceId"],
        r2["resourceId"],
    }
