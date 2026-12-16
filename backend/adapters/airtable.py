"""Airtable adapter: sync areas and tools into the in-memory resource cache.

Run with: python -m backend.adapters.airtable --apply
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

import requests

from ..config import as_bool, get_config
from ..resource_cache import cache as resource_cache

log = logging.getLogger("adapter.airtable")


def _airtable_url(base_id: str, table: str) -> str:
    return f"https://api.airtable.com/v0/{base_id}/{table}"


def _airtable_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {get_config('airtable/token')}",
        "Accept": "application/json",
    }


def _fetch_table(table: str) -> list[dict[str, Any]]:
    base_id = get_config("airtable/base_id")
    url = _airtable_url(str(base_id), table)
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


def _linked_name(value: Any, area_by_id: dict[str, str]) -> str:
    if isinstance(value, list):
        names = [area_by_id.get(str(item), str(item)) for item in value]
        return names[0] if names else ""
    return area_by_id.get(str(value), str(value or ""))


def _field(record: dict[str, Any], key: str, default: Any = None) -> Any:
    return record.get("fields", {}).get(key, default)


def _scalar(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def sync_airtable(
    apply: bool = True,
    filter_codes: set[str] | None = None,
    exclude_areas: set[str] | None = None,
) -> list[str]:
    if not as_bool(get_config("airtable/enabled"), default=False) and not get_config(
        "airtable/token"
    ):
        raise RuntimeError(
            "Airtable is not configured (set airtable/enabled=true and airtable/token)"
        )

    log.info("Fetching Airtable areas...")
    areas_raw = _fetch_table(str(get_config("airtable/tables/areas")))
    area_field_name = str(get_config("airtable/fields/areas/name", "Name"))
    area_color_field = str(get_config("airtable/fields/areas/color", "Color"))
    area_by_id = {
        record["id"]: str(_field(record, area_field_name) or record["id"])
        for record in areas_raw
    }
    area_colors = {
        area_by_id[record["id"]]: _field(record, area_color_field)
        for record in areas_raw
        if _field(record, area_color_field)
    }

    log.info("Fetching Airtable tools...")
    tools_raw = _fetch_table(str(get_config("airtable/tables/tools")))
    tool_name_field = str(get_config("airtable/fields/tools/name", "Tool Name"))
    tool_area_field = str(get_config("airtable/fields/tools/area", "Shop Area"))
    tool_code_field = str(get_config("airtable/fields/tools/tool_code", "Tool Code"))
    clearance_field = str(
        get_config("airtable/fields/tools/clearance_code", "Clearance Code")
    )
    status_field = str(get_config("airtable/fields/tools/status", "Current Status"))
    reservable_field = str(get_config("airtable/fields/tools/reservable", "Reservable"))
    booked_id_field = str(
        get_config("airtable/fields/tools/booked_resource_id", "BookedResourceId")
    )

    changes: list[str] = []
    filter_codes = {c.upper() for c in (filter_codes or set())}
    exclude_areas = {a.lower() for a in (exclude_areas or set())}

    for record in tools_raw:
        tool_name = str(_field(record, tool_name_field) or "").strip()
        if not tool_name:
            continue
        tool_code = str(_field(record, tool_code_field) or "").strip()
        area = _linked_name(_field(record, tool_area_field), area_by_id).strip()
        if not area:
            log.warning("Skipping tool '%s' with no area", tool_name)
            continue
        if filter_codes and tool_code.upper() not in filter_codes:
            continue
        if area.lower() in exclude_areas:
            continue
        reservable = bool(_field(record, reservable_field, False))
        status_text = str(_field(record, status_field) or "").strip().lower()
        status = (
            1
            if status_text.startswith(("green", "yellow", "available", "operational"))
            else 2
        )
        clearance = _linked_name(_field(record, clearance_field), {}) or ""
        color = area_colors.get(area) or ""
        name = f"{area} - {tool_name}"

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
            "statusId": status if reservable else 2,
            "color": color,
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
            changes.append(f"{'Create' if apply else 'Would create'} {name}")
            if apply:
                resource_cache.upsert_resource(payload)
            continue

        current = resource_cache.get_resource(int(existing["resourceId"]))
        if _resource_changed(current, payload):
            changes.append(
                f"{'Update' if apply else 'Would update'} #{existing['resourceId']} {name}"
            )
            if apply:
                payload["resourceId"] = int(existing["resourceId"])
                resource_cache.upsert_resource(payload)
        else:
            log.info("Unchanged %s", name)

    return changes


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync Airtable tools/areas into the in-memory resource cache"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Apply changes (default is dry-run)"
    )
    parser.add_argument("--filter", help="Comma-separated tool codes to restrict sync")
    parser.add_argument("--exclude-areas", help="Comma-separated area names to exclude")
    parser.add_argument("--verbose", action="store_true", help="Verbose logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    filter_codes = set(args.filter.split(",")) if args.filter else None
    exclude_areas = set(args.exclude_areas.split(",")) if args.exclude_areas else None
    try:
        changes = sync_airtable(
            apply=args.apply,
            filter_codes=filter_codes,
            exclude_areas=exclude_areas,
        )
    except Exception as exc:
        log.exception("Airtable sync failed: %s", exc)
        return 1
    for change in changes:
        print(change)
    print(
        f"{len(changes)} change(s) {'applied' if args.apply else 'detected (dry-run)'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
