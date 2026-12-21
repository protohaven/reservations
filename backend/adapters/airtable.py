"""Resource adapter for the in-memory resource cache.

Reads tools and areas from NocoDB in development or Airtable in production,
based on ``general/db_mode``. This module is called by the scheduler during
normal operation and has no command-line entry point.
"""

from __future__ import annotations

import ast
import logging
from typing import Any
from urllib.parse import urljoin

import requests

from ..config import as_bool, get_config
from ..resource_cache import cache as resource_cache

log = logging.getLogger("adapter.airtable")


def db_mode() -> str:
    """Return the configured resource database backend."""
    return str(get_config("general/db_mode", "nocodb")).strip().lower()


def tools_table_url() -> str:
    """Return the table URL admins use to edit tools outside this app."""
    configured = str(get_config("airtable/tools_url") or "").strip()
    if configured:
        return configured
    base_id = str(get_config("airtable/base_id") or "").strip()
    table = str(get_config("airtable/tables/tools") or "").strip()
    if base_id and table:
        return f"https://airtable.com/{base_id}/{table}"
    return "https://airtable.com/"


def _airtable_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {get_config('airtable/token')}",
        "Accept": "application/json",
    }


def _fetch_airtable_table(table: str) -> list[dict[str, Any]]:
    base_id = get_config("airtable/base_id")
    url = f"https://api.airtable.com/v0/{base_id}/{table}"
    headers = _airtable_headers()
    records: list[dict[str, Any]] = []
    offset = None
    while True:
        params = {"pageSize": 100}
        if offset:
            params["offset"] = offset
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        records.extend(data.get("records", []))
        offset = data.get("offset")
        if not offset:
            break
    return records


def _fetch_nocodb_table(base_id: str, table: str) -> list[dict[str, Any]]:
    base_url = str(get_config("nocodb/requests/url")).rstrip("/")
    url = f"{base_url}/api/v3/data/{base_id}/{table}/records"
    headers = {
        "xc-token": str(get_config("nocodb/requests/token") or ""),
        "Accept": "application/json",
    }
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    while url:
        if url in seen:
            raise RuntimeError(f"NocoDB pagination did not advance for {url}")
        seen.add(url)
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        records.extend(data.get("records", data.get("list", [])))
        next_url = data.get("next")
        url = urljoin(url, next_url) if next_url else None
    return records


def _linked_name(value: Any, name_by_id: dict[str, str]) -> str:
    """Return a linked record's display name for Airtable or NocoDB shapes."""
    if isinstance(value, dict):
        record_id = value.get("id", value.get("Id"))
        if record_id is not None and str(record_id) in name_by_id:
            return name_by_id[str(record_id)]
        return str(value.get("title") or value.get("name") or record_id or "")
    if isinstance(value, list):
        names = []
        for item in value:
            name = _linked_name(item, name_by_id)
            if name:
                names.append(name)
        return names[0] if names else ""
    return name_by_id.get(str(value), str(value or ""))


def _field(record: dict[str, Any], key: str, default: Any = None) -> Any:
    if "fields" in record and isinstance(record["fields"], dict):
        return record["fields"].get(key, default)
    return record.get(key, default)


def _record_id(record: dict[str, Any]) -> str:
    raw = record.get("id", record.get("Id"))
    return str(raw) if raw is not None else ""


def _scalar(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _link_url(value: Any) -> str:
    """Return an openable URL from an Airtable link-style tool field.

    The field arrives as a plain URL, a list of linked records or a
    ``{"label": ..., "url": ...}`` object (sometimes serialised as a string).
    Unwrap whichever shape shows up and only keep URLs a browser can follow,
    so the app never renders a relative link built from a dict repr.
    """
    if isinstance(value, list):
        for item in value:
            url = _link_url(item)
            if url:
                return url
        return ""
    if isinstance(value, dict):
        for key in ("url", "URL", "href", "link"):
            url = _link_url(value.get(key))
            if url:
                return url
        return ""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text:
        return ""
    if text[0] in "{[":
        try:
            parsed = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return ""
        return _link_url(parsed)
    if not text.startswith(("http://", "https://")):
        return ""
    # Airtable view filters can contain raw spaces; encode them for hrefs.
    return text.replace(" ", "%20")


def _attachment_url(value: Any, base_url: str = "") -> str:
    """Return a displayable URL from an Airtable/NocoDB attachment field."""
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list) or not value:
        return ""
    first = value[0]
    if isinstance(first, str):
        return first.strip()
    if not isinstance(first, dict):
        return ""
    thumbs = first.get("thumbnails") or {}
    url = str(
        thumbs.get("large", {}).get("url")
        or thumbs.get("full", {}).get("url")
        or first.get("url")
        or ""
    )
    if url:
        return url
    path = first.get("path")
    if path and base_url:
        return f"{base_url.rstrip('/')}/{str(path).lstrip('/')}"
    return ""


def _status_name(value: Any) -> str:
    """Map a free-text tool status onto the red/green/yellow colour state."""
    status_text = str(value or "").strip().lower()
    if status_text.startswith(("green", "available", "operational")):
        return "green"
    if status_text.startswith("yellow"):
        return "yellow"
    return "red"


def _status_text(value: Any) -> str:
    """Return the human wording of a tool status.

    Airtable statuses read like ``Green - Working Normally``; the app shows the
    wording after the colour, e.g. ``Working Normally``.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    for separator in ("-", "–", "—", ":"):
        head, sep, tail = text.partition(separator)
        if sep and tail.strip():
            return tail.strip()
        if sep:
            return head.strip()
    return text


def _drop_non_reservable(
    record: dict[str, Any],
    *,
    name: str,
    tool_code: str,
    booked_id_field: str,
    changes: list[str],
) -> None:
    """Remove a cached resource that is no longer marked reservable."""
    resource_id = _scalar(_field(record, booked_id_field))
    existing = (
        resource_cache.get_resource(int(resource_id))
        if resource_id is not None
        else None
    )
    if existing is None and tool_code:
        existing = resource_cache.find_by_tool_code(tool_code)
    if existing is None:
        log.debug("Ignoring non-reservable tool %s", name)
        return
    resource_cache.delete_resource(int(existing["resourceId"]))
    changes.append(f"Remove #{existing['resourceId']} {name} (not reservable)")
    log.info("Removed non-reservable tool %s", name)


def _sync_tools(
    tools_raw: list[dict[str, Any]],
    area_by_id: dict[str, str],
    area_colors: dict[str, str],
    image_base_url: str,
) -> list[str]:
    tool_name_field = str(get_config("airtable/fields/tools/name", "Tool Name"))
    tool_area_field = str(get_config("airtable/fields/tools/area", "Shop Area"))
    tool_code_field = str(get_config("airtable/fields/tools/tool_code", "Tool Code"))
    clearance_field = str(
        get_config("airtable/fields/tools/clearance_code", "Clearance Code")
    )
    status_field = str(get_config("airtable/fields/tools/status", "Current Status"))
    status_message_field = str(
        get_config("airtable/fields/tools/status_message", "Status Message")
    )
    reservable_field = str(get_config("airtable/fields/tools/reservable", "Reservable"))
    image_field = str(get_config("airtable/fields/tools/image", "Image"))
    history_field = str(get_config("airtable/fields/tools/history", "History"))
    tutorial_field = str(get_config("airtable/fields/tools/tutorial", "Tutorial"))
    booked_id_field = str(
        get_config("airtable/fields/tools/booked_resource_id", "BookedResourceId")
    )

    changes: list[str] = []
    for record in tools_raw:
        tool_name = str(_field(record, tool_name_field) or "").strip()
        if not tool_name:
            continue
        tool_code = str(_field(record, tool_code_field) or "").strip()
        area = _linked_name(_field(record, tool_area_field), area_by_id).strip()
        if not area:
            log.warning("Skipping tool '%s' with no area", tool_name)
            continue
        reservable = as_bool(_field(record, reservable_field, False))
        if not reservable:
            # Tools that cannot be reserved are never stored in the resource
            # cache (they were previously mirrored with a forced red status).
            _drop_non_reservable(
                record,
                name=tool_name,
                tool_code=tool_code,
                booked_id_field=booked_id_field,
                changes=changes,
            )
            continue
        raw_status = _field(record, status_field)
        status_name = _status_name(raw_status)
        status_text = _status_text(raw_status)
        # The free-text "Status Message" is what the booking form shows;
        # the colour state alone says little about why a tool is offline.
        status_message = str(_field(record, status_message_field) or "").strip()
        status = 1 if status_name in ("green", "yellow") else 2
        clearance = _linked_name(_field(record, clearance_field), {}) or ""
        color = area_colors.get(area) or ""
        image_url = _attachment_url(_field(record, image_field), image_base_url)
        history_url = _link_url(_field(record, history_field))
        tutorial_url = _link_url(_field(record, tutorial_field))
        name = tool_name

        resource_id = _scalar(_field(record, booked_id_field))
        existing = (
            resource_cache.get_resource(int(resource_id))
            if resource_id is not None
            else None
        )
        if existing is None and tool_code:
            existing = resource_cache.find_by_tool_code(tool_code)

        attrs = []
        for attr_id, value in (
            (
                int(get_config("booked/resource_custom_attribute/tool_code", 3)),
                tool_code,
            ),
            (int(get_config("booked/resource_custom_attribute/area", 2)), area),
            (
                int(get_config("booked/resource_custom_attribute/clearance_code", 4)),
                clearance,
            ),
        ):
            if value is not None:
                attrs.append({"attributeId": attr_id, "attributeValue": value})

        payload = {
            "name": name,
            "statusId": status,
            "status": status_name,
            "statusText": status_text,
            "statusMessage": status_message,
            "color": color,
            "imageUrl": image_url,
            "historyUrl": history_url,
            "tutorialUrl": tutorial_url,
            "customAttributes": attrs,
            "typeId": str(get_config("booked/tool_type_id", 1)),
            "scheduleId": get_config("booked/schedule_id", 1),
            "allowMultiday": area == "3D Printing",
        }
        if resource_id is not None:
            payload["resourceId"] = int(resource_id)
        elif existing is not None:
            payload["resourceId"] = int(existing["resourceId"])

        if existing is None:
            changes.append(f"Create {name}")
            resource_cache.upsert_resource(payload)
            continue

        current = resource_cache.get_resource(int(existing["resourceId"]))
        if _resource_changed(current, payload):
            changes.append(f"Update #{existing['resourceId']} {name}")
            payload["resourceId"] = int(existing["resourceId"])
            resource_cache.upsert_resource(payload)
        else:
            log.info("Unchanged %s", name)

    return changes


def sync_resources() -> list[str]:
    """Load areas and tools into the in-memory resource cache."""
    mode = db_mode()
    if mode == "airtable":
        if not as_bool(get_config("airtable/enabled"), default=False) or not get_config(
            "airtable/token"
        ):
            raise RuntimeError(
                "Airtable is not configured (set airtable/enabled=true and airtable/token)"
            )
        areas_raw = _fetch_airtable_table(str(get_config("airtable/tables/areas")))
        tools_raw = _fetch_airtable_table(str(get_config("airtable/tables/tools")))
        image_base_url = ""
        log.info(
            "Loaded %d areas and %d tools from Airtable", len(areas_raw), len(tools_raw)
        )
    elif mode == "nocodb":
        base_id = str(get_config("nocodb/data/tools_and_equipment/base_id"))
        areas_table = str(get_config("nocodb/data/tools_and_equipment/areas"))
        tools_table = str(get_config("nocodb/data/tools_and_equipment/tools"))
        if not base_id or not areas_table or not tools_table:
            raise RuntimeError("NocoDB tools_and_equipment data IDs are not configured")
        areas_raw = _fetch_nocodb_table(base_id, areas_table)
        tools_raw = _fetch_nocodb_table(base_id, tools_table)
        image_base_url = str(get_config("nocodb/requests/url")).rstrip("/")
        log.info(
            "Loaded %d areas and %d tools from NocoDB", len(areas_raw), len(tools_raw)
        )
    else:
        raise RuntimeError(f"Unsupported resource database mode: {mode}")

    area_field_name = str(get_config("airtable/fields/areas/name", "Name"))
    area_by_id = {
        _record_id(record): str(_field(record, area_field_name) or _record_id(record))
        for record in areas_raw
    }
    area_color_field = str(get_config("airtable/fields/areas/color", "Color"))
    area_colors = {
        area_by_id[_record_id(record)]: _field(record, area_color_field)
        for record in areas_raw
        if _record_id(record) and _field(record, area_color_field)
    }

    return _sync_tools(tools_raw, area_by_id, area_colors, image_base_url)


def _resource_changed(resource: dict[str, Any], payload: dict[str, Any]) -> bool:
    if not resource:
        return True
    for key, value in payload.items():
        if key == "customAttributes":
            current = {
                str(a.get("id")): str(a.get("value"))
                for a in resource.get("customAttributes", [])
            }
            wanted = {
                str(a.get("attributeId")): str(a.get("attributeValue")) for a in value
            }
            if current != wanted:
                return True
        elif str(resource.get(key)) != str(value):
            return True
    return False
