"""Tests for how tools are mirrored into the in-memory resource cache."""

# pylint: disable=protected-access

from backend.adapters import airtable
from backend.resource_cache import cache as resource_cache


def _tool(
    name,
    code,
    status,
    *,
    reservable=True,
    area="area-1",
    history=None,
    tutorial=None,
    status_message=None,
):
    fields = {
        "Tool Name": name,
        "Shop Area": [area],
        "Tool Code": code,
        "Current Status": status,
        "Reservable": reservable,
    }
    if history is not None:
        fields["History"] = history
    if tutorial is not None:
        fields["Tutorial"] = tutorial
    if status_message is not None:
        fields["Status Message"] = status_message
    return {"fields": fields}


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


def test_status_text_keeps_the_wording_after_the_colour():
    _sync(
        [
            _tool("Table Saw", "TS1", "Green - Working Normally"),
            _tool("Band Saw", "BS1", "Yellow - Needs a new blade"),
            _tool("Old Mill", "OM1", "Red - Out of service"),
            _tool("Planer", "PL1", "Working Normally"),
        ]
    )

    by_name = {r["name"]: r for r in resource_cache.list_resources()}
    assert by_name["Table Saw"]["statusText"] == "Working Normally"
    assert by_name["Band Saw"]["statusText"] == "Needs a new blade"
    assert by_name["Old Mill"]["statusText"] == "Out of service"
    assert by_name["Planer"]["statusText"] == "Working Normally"
    # The colour state is unchanged by the wording.
    assert by_name["Band Saw"]["status"] == "yellow"


def test_status_message_is_read_from_the_status_message_field():
    _sync(
        [
            _tool(
                "Table Saw",
                "TS1",
                "Green",
                status_message="Blade guard is off for adjustment",
            ),
            _tool("Planer", "PL1", "Green"),
        ]
    )

    by_name = {r["name"]: r for r in resource_cache.list_resources()}
    assert by_name["Table Saw"]["statusMessage"] == "Blade guard is off for adjustment"
    assert by_name["Planer"]["statusMessage"] == ""
    # The message is separate from the red/green/yellow colour state.
    assert by_name["Table Saw"]["status"] == "green"


def test_tutorial_url_is_read_from_the_tutorial_field():
    _sync(
        [
            _tool(
                "Band Saw",
                "BS1",
                "Green - Working Normally",
                tutorial="https://learn.example.org/band-saw",
            ),
            _tool(
                "Planer",
                "PL1",
                "Green - Working Normally",
                tutorial=[{"label": "Tutorial", "url": "https://learn.example.org/x"}],
            ),
            _tool("Table Saw", "TS1", "Green - Working Normally"),
        ]
    )

    by_name = {r["name"]: r for r in resource_cache.list_resources()}
    assert by_name["Band Saw"]["tutorialUrl"] == "https://learn.example.org/band-saw"
    # The tutorial field is link-shaped in NocoDB too.
    assert by_name["Planer"]["tutorialUrl"] == "https://learn.example.org/x"
    assert by_name["Table Saw"]["tutorialUrl"] == ""


def test_history_url_is_unwrapped_from_airtable_link_objects():
    history_link = {
        "label": "Maintenance History",
        "url": "https://airtable.com/app123/tbl456?filter_Equipment Record=Band Saw",
    }

    _sync(
        [
            _tool("Band Saw", "BS1", "Yellow", history=[history_link]),
            _tool("Planer", "PL1", "Yellow", history=history_link),
            _tool("Jointer", "JN1", "Yellow", history="https://example.com/jointer"),
            _tool("Old Mill", "OM1", "Red", history=[{"label": "Maintenance History"}]),
            _tool("Table Saw", "TS1", "Green", history="{not a url}"),
        ]
    )

    by_name = {r["name"]: r for r in resource_cache.list_resources()}
    expected = "https://airtable.com/app123/tbl456?filter_Equipment%20Record=Band%20Saw"
    assert by_name["Band Saw"]["historyUrl"] == expected
    assert by_name["Planer"]["historyUrl"] == expected
    assert by_name["Jointer"]["historyUrl"] == "https://example.com/jointer"
    # Shapes without a usable URL must not leak a dict repr into the link.
    assert by_name["Old Mill"]["historyUrl"] == ""
    assert by_name["Table Saw"]["historyUrl"] == ""


def test_history_url_accepts_a_serialised_link_object():
    serialised = str(
        {
            "label": "Maintenance History",
            "url": "https://airtable.com/app123/tbl456?filter_Equipment Record=Table Saw",
        }
    )

    _sync([_tool("Table Saw", "TS1", "Yellow", history=serialised)])

    assert resource_cache.list_resources()[0]["historyUrl"] == (
        "https://airtable.com/app123/tbl456?filter_Equipment%20Record=Table%20Saw"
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
