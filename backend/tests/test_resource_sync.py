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


def test_set_status_keeps_colour_state_in_sync():
    resource = resource_cache.upsert_resource(
        {"name": "Table Saw", "statusId": 1, "status": "yellow"}
    )

    unavailable = resource_cache.set_status(resource["resourceId"], 2)
    assert (unavailable["status"], unavailable["statusId"]) == ("red", 2)

    available = resource_cache.set_status(resource["resourceId"], 1)
    assert (available["status"], available["statusId"]) == ("green", 1)
