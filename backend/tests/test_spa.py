"""Tests for static asset serving and the SPA fallback."""

# pylint: disable=unused-argument


def test_missing_asset_returns_404_not_html(client):
    resp = client.get("/_app/immutable/entry/start.YPKXtWXl.js")
    assert resp.status_code == 404
    assert "text/html" not in resp.headers["Content-Type"]


def test_unknown_path_returns_404_not_html(client):
    # e.g. an OIDC redirect_uri pointing at a path this app never serves.
    resp = client.get("/oidc/callback")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "not found"


def test_root_still_served(client):
    resp = client.get("/")
    assert resp.status_code == 200


def test_api_paths_still_404_as_json(client):
    resp = client.get("/api/does-not-exist")
    assert resp.status_code in (401, 404)
    assert resp.is_json
