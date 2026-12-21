"""Tests for how tools are mirrored into the in-memory resource cache."""

# pylint: disable=protected-access

from backend.adapters import airtable
from backend.resource_cache import cache as resource_cache


def _tool(name, code, status, reservable=True, area="area-1"):
    return {
        "fields": {
            "Tool Name": name,
            "Shop Area": [area],
            "Tool Code": code,
            "Current Status": status,
            "Reservable": reservable,
        }
    }


def _sync(tools):
    return airtable._sync_tools(tools, {"area-1": "Woodshop"}, {}, "")


def test_non_reservable_tools_are_not_synced():
    changes = _sync(
        [
            _tool("Table Saw", "TS1", "Green"),
            _tool("Storage Rack", "SR1", "Green", reservable=False),
        ]
    )

    assert [r["name"] for r in resource_cache.list_resources()] == ["Table Saw"]
    assert changes == ["Create Table Saw"]


def test_tool_that_stops_being_reservable_is_removed():
    _sync([_tool("Storage Rack", "SR1", "Green")])
    assert [r["name"] for r in resource_cache.list_resources()] == ["Storage Rack"]

    changes = _sync([_tool("Storage Rack", "SR1", "Green", reservable=False)])

    assert resource_cache.list_resources() == []
    assert len(changes) == 1
    assert "not reservable" in changes[0]


def test_status_is_the_tool_colour_state():
    _sync(
        [
            _tool("Table Saw", "TS1", "Green - Ready"),
            _tool("Band Saw", "BS1", "Yellow - Needs a new blade"),
            _tool("Old Mill", "OM1", "Red - Out of service"),
        ]
    )

    by_name = {r["name"]: r for r in resource_cache.list_resources()}
    assert (by_name["Table Saw"]["status"], by_name["Table Saw"]["statusId"]) == (
        "green",
        1,
    )
    assert (by_name["Band Saw"]["status"], by_name["Band Saw"]["statusId"]) == (
        "yellow",
        1,
    )
    assert (by_name["Old Mill"]["status"], by_name["Old Mill"]["statusId"]) == (
        "red",
        2,
    )


def _tools_table_url(monkeypatch, **values):
    monkeypatch.setattr(
        airtable, "get_config", lambda path, default=None: values.get(path, default)
    )
    return airtable.tools_table_url()


def test_tools_table_url_is_derived_from_base_and_table(monkeypatch):
    url = _tools_table_url(
        monkeypatch,
        **{"airtable/base_id": "app123", "airtable/tables/tools": "tblTools"},
    )
    assert url == "https://airtable.com/app123/tblTools"


def test_tools_table_url_prefers_configured_url(monkeypatch):
    url = _tools_table_url(
        monkeypatch,
        **{
            "airtable/tools_url": "https://nocodb.example.org/tools",
            "airtable/base_id": "app123",
            "airtable/tables/tools": "tblTools",
        },
    )
    assert url == "https://nocodb.example.org/tools"


def test_tools_table_url_falls_back_to_airtable_home(monkeypatch):
    assert _tools_table_url(monkeypatch) == "https://airtable.com/"
