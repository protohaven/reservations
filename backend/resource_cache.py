"""In-memory resource cache populated by Airtable or the Booked API.

Resource rows are intentionally not persisted. The Airtable adapter is the
source of truth and refreshes this cache at startup or via CLI sync.
"""

from __future__ import annotations

import threading
import zlib
from copy import deepcopy
from typing import Any, Optional

from .config import get_config


def _attr_id(key: str, default: int) -> int:
    return int(get_config(f"booked/resource_custom_attribute/{key}", default))


def _normalize_attributes(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, str):
        import json

        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return []
    out: list[dict[str, Any]] = []
    for attr in raw or []:
        if not isinstance(attr, dict):
            continue
        attr_id = attr.get("id", attr.get("attributeId"))
        value = attr.get("value", attr.get("attributeValue", ""))
        if attr_id is not None:
            out.append({"id": attr_id, "value": value})
    return out


def _attr_map(attrs: list[dict[str, Any]]) -> dict[int, str]:
    return {int(a["id"]): str(a["value"]) for a in attrs if a.get("id") is not None}


def _stable_id(value: str) -> int:
    return zlib.crc32(value.encode("utf8"))


class ResourceCache:
    def __init__(self) -> None:
        self._resources: dict[int, dict[str, Any]] = {}
        self._lock = threading.RLock()

    def clear(self) -> None:
        with self._lock:
            self._resources.clear()

    def resource_ids(self) -> list[int]:
        with self._lock:
            return sorted(self._resources)

    def upsert_resource(self, data: dict[str, Any]) -> dict[str, Any]:
        attrs = _normalize_attributes(data.get("customAttributes"))
        attr_map = _attr_map(attrs)
        area_attr = _attr_id("area", 2)
        code_attr = _attr_id("tool_code", 3)
        clearance_attr = _attr_id("clearance_code", 4)

        raw_id = data.get("resourceId", data.get("id"))
        resource_id = (
            int(raw_id)
            if raw_id is not None
            else _stable_id(str(data.get("name") or ""))
        )
        resource = {
            "resourceId": resource_id,
            "id": resource_id,
            "name": str(data.get("name") or "Unnamed resource"),
            "statusId": int(data.get("statusId", 1)),
            "status": str(data.get("status") or ""),
            "scheduleId": int(
                data.get("scheduleId", get_config("booked/schedule_id", 1))
            ),
            "typeId": str(data.get("typeId", get_config("booked/tool_type_id", 1))),
            "location": data.get("location"),
            "description": data.get("description"),
            "color": data.get("color"),
            "imageUrl": str(data.get("imageUrl") or ""),
            "historyUrl": str(data.get("historyUrl") or ""),
            "allowMultiday": bool(data.get("allowMultiday", False)),
            "requiresApproval": bool(data.get("requiresApproval", False)),
            "maxConcurrentReservations": int(data.get("maxConcurrentReservations", 1)),
            "autoReleaseMinutes": data.get("autoReleaseMinutes"),
            "customAttributes": attrs,
            "area": attr_map.get(area_attr, str(data.get("area") or "")),
            "toolCode": attr_map.get(code_attr, str(data.get("toolCode") or "")),
            "clearanceCode": attr_map.get(
                clearance_attr, str(data.get("clearanceCode") or "")
            ),
        }
        with self._lock:
            self._resources[resource_id] = resource
        return self.get_resource(resource_id)  # type: ignore[return-value]

    def get_resource(self, resource_id: int) -> Optional[dict[str, Any]]:
        with self._lock:
            resource = self._resources.get(int(resource_id))
        return deepcopy(resource) if resource else None

    def list_resources(self) -> list[dict[str, Any]]:
        with self._lock:
            return deepcopy(list(self._resources.values()))

    def find_by_tool_code(self, tool_code: str) -> Optional[dict[str, Any]]:
        wanted = tool_code.strip().upper()
        if not wanted:
            return None
        with self._lock:
            for resource in self._resources.values():
                if str(resource.get("toolCode") or "").upper() == wanted:
                    return deepcopy(resource)
        return None

    def delete_resource(self, resource_id: int) -> None:
        with self._lock:
            self._resources.pop(int(resource_id), None)

    def set_status(self, resource_id: int, status_id: int) -> Optional[dict[str, Any]]:
        with self._lock:
            resource = self._resources.get(int(resource_id))
            if not resource:
                return None
            resource["statusId"] = int(status_id)
            # Keep the colour state in sync with the numeric status so the
            # admin Resources tab never shows a mismatched badge.
            resource["status"] = "green" if int(status_id) == 1 else "red"
        return self.get_resource(resource_id)

    def grouped_by_area(self) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for resource in self.list_resources():
            area = resource.get("area") or "Unassigned"
            out.setdefault(area, []).append(resource)
        return dict(sorted(out.items()))

    def groups(self) -> list[dict[str, Any]]:
        members_group_id = int(get_config("booked/members_group_id", 1))
        groups: list[dict[str, Any]] = [
            {
                "id": members_group_id,
                "name": "Members",
                "is_members": 1,
                "created_at": None,
            }
        ]
        for area in self.grouped_by_area():
            groups.append(
                {
                    "id": _stable_id(area),
                    "name": area,
                    "is_members": 0,
                    "created_at": None,
                }
            )
        return groups

    def group(self, group_id: int) -> Optional[dict[str, Any]]:
        members_group_id = int(get_config("booked/members_group_id", 1))
        if int(group_id) == members_group_id:
            return {
                "id": members_group_id,
                "name": "Members",
                "isMembers": True,
                "users": [],
                "permissions": [
                    f"/Web/Services/Resources/{rid}" for rid in self.resource_ids()
                ],
            }
        for area, resources in self.grouped_by_area().items():
            if _stable_id(area) == int(group_id):
                return {
                    "id": int(group_id),
                    "name": area,
                    "isMembers": False,
                    "users": [],
                    "permissions": [
                        f"/Web/Services/Resources/{r['resourceId']}" for r in resources
                    ],
                }
        return None


cache = ResourceCache()
