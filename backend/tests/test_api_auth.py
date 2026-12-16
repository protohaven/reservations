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
