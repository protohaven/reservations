"""SQLite storage helpers for the reservation system."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from flask import g

from .config import as_csv, get_config

TZ = timezone(timedelta(hours=-5))  # America/New_York, fixed offset for this app
UTC = timezone.utc


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def parse_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        dt = dt.replace(tzinfo=TZ)
    return dt


def to_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC)


def to_local(dt: datetime) -> datetime:
    return dt.astimezone(TZ)


def store_dt(value: Any) -> Optional[str]:
    dt = parse_dt(value)
    return to_utc(dt).isoformat() if dt else None


def display_dt(value: Any) -> Optional[str]:
    dt = parse_dt(value)
    return to_local(dt).isoformat() if dt else None


def _connect() -> sqlite3.Connection:
    path = get_config("database/path", "reservations.db")
    if path != ":memory:":
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if not hasattr(g, "reservations_db"):
        g.reservations_db = _connect()
    return g.reservations_db


def close_db(_exc=None) -> None:
    conn = g.pop("reservations_db", None)
    if conn is not None:
        conn.close()


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    neon_id TEXT UNIQUE,
    username TEXT UNIQUE NOT NULL,
    email TEXT UNIQUE NOT NULL,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    password TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT 'America/New_York',
    language TEXT NOT NULL DEFAULT 'en_us',
    is_admin INTEGER NOT NULL DEFAULT 0,
    roles TEXT NOT NULL DEFAULT '[]',
    clearances TEXT NOT NULL DEFAULT '[]',
    member INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    is_members INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS group_users (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, user_id)
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

CREATE TABLE IF NOT EXISTS resources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    status_id INTEGER NOT NULL DEFAULT 1,
    schedule_id INTEGER NOT NULL DEFAULT 1,
    type_id INTEGER NOT NULL DEFAULT 1,
    location TEXT,
    description TEXT,
    color TEXT,
    allow_multiday INTEGER NOT NULL DEFAULT 0,
    requires_approval INTEGER NOT NULL DEFAULT 0,
    max_concurrent_reservations INTEGER NOT NULL DEFAULT 1,
    auto_release_minutes INTEGER,
    custom_attributes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS group_permissions (
    group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    resource_id INTEGER NOT NULL REFERENCES resources(id) ON DELETE CASCADE,
    PRIMARY KEY (group_id, resource_id)
);

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_number TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resource_id INTEGER NOT NULL REFERENCES resources(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    description TEXT,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reminder_sent INTEGER NOT NULL DEFAULT 0,
    cancellation_notified INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_reservations_start ON reservations(start_time);
CREATE INDEX IF NOT EXISTS idx_reservations_end ON reservations(end_time);
CREATE INDEX IF NOT EXISTS idx_reservations_resource ON reservations(resource_id);
CREATE INDEX IF NOT EXISTS idx_reservations_user ON reservations(user_id);
"""


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        conn.execute("INSERT OR IGNORE INTO schedules(id, name) VALUES (1, 'Default')")
        conn.execute(
            "INSERT OR IGNORE INTO groups(id, name, is_members, created_at) "
            "VALUES (1, 'Members', 1, ?)",
            (now_iso(),),
        )
        conn.execute(
            "INSERT OR IGNORE INTO users"
            "(id, neon_id, username, email, first_name, last_name, password, "
            "timezone, language, is_admin, roles, clearances, member, created_at, updated_at) "
            "VALUES (103, 'automation', 'system', 'system@protohaven.org', 'System', "
            "'Reservations', '', 'America/New_York', 'en_us', 1, '[\"Automation\"]', "
            "'[]', 1, ?, ?)",
            (now_iso(), now_iso()),
        )
        # Always put the automation user in the Members group.
        conn.execute(
            "INSERT OR IGNORE INTO group_users(group_id, user_id) VALUES (1, 103)"
        )


# ----------------------------- users -----------------------------


def _user_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "neonId": row["neon_id"],
        "username": row["username"],
        "emailAddress": row["email"],
        "email": row["email"],
        "firstName": row["first_name"],
        "lastName": row["last_name"],
        "timezone": row["timezone"],
        "language": row["language"],
        "isAdmin": bool(row["is_admin"]),
        "roles": json.loads(row["roles"] or "[]"),
        "clearances": json.loads(row["clearances"] or "[]"),
        "member": bool(row["member"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def admin_role_names() -> set[str]:
    roles: set[str] = set(as_csv(get_config("auth/admin_roles")))
    api_role = get_config("auth/api_server_role")
    if api_role:
        roles.add(str(api_role).strip())
    return {r for r in roles if r}


def roles_are_admin(roles: list[str] | None) -> bool:
    if not roles:
        return False
    wanted = admin_role_names()
    return bool(wanted.intersection({str(r) for r in roles}))


def get_user(user_id: int) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _user_to_dict(row) if row else None


def get_user_by_email(email: str) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE lower(email) = lower(?)", (email,)
        ).fetchone()
    return _user_to_dict(row) if row else None


def list_users() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
    return [_user_to_dict(row) for row in rows]


def ensure_oidc_user(claims: dict[str, Any]) -> int:
    email = claims.get("email") or f"{claims.get('sub', 'unknown')}@oidc.local"
    neon_id = str(claims.get("sub") or claims.get("neon_id") or email)
    roles = list(claims.get("roles") or [])
    name = claims.get("name") or email.split("@")[0]
    parts = name.split(" ", 1)
    first_name = parts[0]
    last_name = parts[1] if len(parts) > 1 else ""
    is_admin = 1 if roles_are_admin(roles) else 0
    ts = now_iso()
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM users WHERE neon_id = ? OR lower(email) = lower(?)",
            (neon_id, email),
        ).fetchone()
        if row:
            conn.execute(
                "UPDATE users SET neon_id=?, username=?, email=?, first_name=?, "
                "last_name=?, is_admin=?, roles=?, clearances=?, member=?, updated_at=? "
                "WHERE id=?",
                (
                    neon_id,
                    email,
                    email,
                    first_name,
                    last_name,
                    is_admin,
                    json.dumps(roles),
                    json.dumps(list(claims.get("clearances") or [])),
                    1 if claims.get("member", True) else 0,
                    ts,
                    row["id"],
                ),
            )
            return int(row["id"])
        cur = conn.execute(
            "INSERT INTO users(neon_id, username, email, first_name, last_name, "
            "password, timezone, language, is_admin, roles, clearances, member, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                neon_id,
                email,
                email,
                first_name,
                last_name,
                "",
                "America/New_York",
                "en_us",
                is_admin,
                json.dumps(roles),
                json.dumps(list(claims.get("clearances") or [])),
                1 if claims.get("member", True) else 0,
                ts,
                ts,
            ),
        )
        user_id = int(cur.lastrowid)
        conn.execute(
            "INSERT OR IGNORE INTO group_users(group_id, user_id) VALUES "
            "((SELECT id FROM groups WHERE is_members=1 LIMIT 1), ?)",
            (user_id,),
        )
    return user_id


def create_booked_user(data: dict[str, Any]) -> tuple[Optional[int], list[str]]:
    email = str(data.get("emailAddress") or data.get("email") or "").strip()
    username = str(data.get("userName") or email).strip()
    if not email or not username:
        return None, ["emailAddress and userName are required"]
    ts = now_iso()
    groups = data.get("groups") or []
    with db() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE lower(email)=lower(?) OR username=?",
            (email, username),
        ).fetchone()
        if existing:
            return None, [f"User already exists: {email}"]
        cur = conn.execute(
            "INSERT INTO users(username, email, first_name, last_name, password, "
            "timezone, language, is_admin, roles, clearances, member, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,0,'[]','[]',1,?,?)",
            (
                username,
                email,
                str(data.get("firstName") or ""),
                str(data.get("lastName") or ""),
                str(data.get("password") or ""),
                str(data.get("timezone") or "America/New_York"),
                str(data.get("language") or "en_us"),
                ts,
                ts,
            ),
        )
        user_id = int(cur.lastrowid)
        members_group_id = get_config("booked/members_group_id", 1)
        for group_id in groups:
            conn.execute(
                "INSERT OR IGNORE INTO group_users(group_id, user_id) VALUES (?,?)",
                (int(group_id), user_id),
            )
        if not groups and members_group_id:
            conn.execute(
                "INSERT OR IGNORE INTO group_users(group_id, user_id) VALUES (?,?)",
                (int(members_group_id), user_id),
            )
    return user_id, []


def update_booked_user(user_id: int, data: dict[str, Any]) -> None:
    fields = {
        "username": data.get("userName"),
        "email": data.get("emailAddress"),
        "first_name": data.get("firstName"),
        "last_name": data.get("lastName"),
        "timezone": data.get("timezone"),
        "language": data.get("language"),
    }
    fields = {k: v for k, v in fields.items() if v is not None}
    if not fields:
        return
    assignments = ", ".join(f"{k} = ?" for k in fields)
    with db() as conn:
        conn.execute(
            f"UPDATE users SET {assignments}, updated_at = ? WHERE id = ?",
            (*fields.values(), now_iso(), user_id),
        )


def delete_user(user_id: int) -> None:
    with db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


# ----------------------------- resources -----------------------------


def _parse_attributes(raw: str) -> list[dict[str, Any]]:
    try:
        attrs = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    out = []
    for attr in attrs:
        if not isinstance(attr, dict):
            continue
        value = attr.get("value", attr.get("attributeValue", ""))
        attr_id = attr.get("id", attr.get("attributeId"))
        out.append({"id": attr_id, "value": value})
    return out


def _attr_map(attrs: list[dict[str, Any]]) -> dict[int, str]:
    return {int(a["id"]): str(a["value"]) for a in attrs if a.get("id") is not None}


def resource_area_from_attrs(attrs: list[dict[str, Any]]) -> str:
    area_attr = get_config("booked/resource_custom_attribute/area", 2)
    for attr in attrs:
        if str(attr.get("id")) == str(area_attr):
            return str(attr.get("value") or "")
    return ""


def resource_tool_code_from_attrs(attrs: list[dict[str, Any]]) -> str:
    code_attr = get_config("booked/resource_custom_attribute/tool_code", 3)
    for attr in attrs:
        if str(attr.get("id")) == str(code_attr):
            return str(attr.get("value") or "")
    return ""


def _resource_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    attrs = _parse_attributes(row["custom_attributes"])
    return {
        "resourceId": row["id"],
        "id": row["id"],
        "name": row["name"],
        "statusId": row["status_id"],
        "scheduleId": row["schedule_id"],
        "typeId": str(row["type_id"]),
        "location": row["location"],
        "description": row["description"],
        "color": row["color"],
        "allowMultiday": bool(row["allow_multiday"]),
        "requiresApproval": bool(row["requires_approval"]),
        "maxConcurrentReservations": row["max_concurrent_reservations"],
        "autoReleaseMinutes": row["auto_release_minutes"],
        "customAttributes": attrs,
        "area": resource_area_from_attrs(attrs),
        "toolCode": resource_tool_code_from_attrs(attrs),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def get_resource(resource_id: int) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM resources WHERE id = ?", (resource_id,)
        ).fetchone()
    return _resource_to_dict(row) if row else None


def list_resources() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM resources ORDER BY name").fetchall()
    return [_resource_to_dict(row) for row in rows]


def resource_area(resource: dict[str, Any]) -> str:
    area_attr = get_config("booked/resource_custom_attribute/area", 2)
    for attr in resource.get("customAttributes", []):
        if str(attr.get("id")) == str(area_attr):
            return str(attr.get("value") or "")
    return ""


def resource_tool_code(resource: dict[str, Any]) -> str:
    code_attr = get_config("booked/resource_custom_attribute/tool_code", 3)
    for attr in resource.get("customAttributes", []):
        if str(attr.get("id")) == str(code_attr):
            return str(attr.get("value") or "")
    return ""


def _normalize_attributes(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            return _normalize_attributes(json.loads(raw))
        except json.JSONDecodeError:
            return []
    out = []
    for attr in raw:
        if not isinstance(attr, dict):
            continue
        attr_id = attr.get("id", attr.get("attributeId"))
        value = attr.get("value", attr.get("attributeValue", ""))
        if attr_id is not None:
            out.append({"id": attr_id, "value": value})
    return out


def create_resource(data: dict[str, Any]) -> dict[str, Any]:
    ts = now_iso()
    custom = json.dumps(_normalize_attributes(data.get("customAttributes")))
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO resources(name, status_id, schedule_id, type_id, location, "
            "description, color, allow_multiday, requires_approval, "
            "max_concurrent_reservations, auto_release_minutes, custom_attributes, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(data.get("name") or "Unnamed resource"),
                int(data.get("statusId", 1)),
                int(data.get("scheduleId", get_config("booked/schedule_id", 1))),
                int(data.get("typeId", get_config("booked/tool_type_id", 1))),
                data.get("location"),
                data.get("description"),
                data.get("color"),
                1 if data.get("allowMultiday") else 0,
                1 if data.get("requiresApproval") else 0,
                int(data.get("maxConcurrentReservations", 1)),
                data.get("autoReleaseMinutes"),
                custom,
                ts,
                ts,
            ),
        )
        resource_id = int(cur.lastrowid)
    sync_area_groups()
    return get_resource(resource_id)  # type: ignore[return-value]


def update_resource(resource_id: int, data: dict[str, Any]) -> Optional[dict[str, Any]]:
    current = get_resource(resource_id)
    if not current:
        return None
    allowed = {
        "name": "name",
        "statusId": "status_id",
        "scheduleId": "schedule_id",
        "typeId": "type_id",
        "location": "location",
        "description": "description",
        "color": "color",
        "allowMultiday": "allow_multiday",
        "requiresApproval": "requires_approval",
        "maxConcurrentReservations": "max_concurrent_reservations",
        "autoReleaseMinutes": "auto_release_minutes",
    }
    fields: dict[str, Any] = {}
    for api_key, column in allowed.items():
        if api_key in data:
            value = data[api_key]
            if api_key in ("allowMultiday", "requiresApproval"):
                value = 1 if value else 0
            fields[column] = value
    if "customAttributes" in data:
        fields["custom_attributes"] = json.dumps(
            _normalize_attributes(data.get("customAttributes"))
        )
    if not fields:
        return current
    assignments = ", ".join(f"{column} = ?" for column in fields)
    values = list(fields.values())
    with db() as conn:
        conn.execute(
            f"UPDATE resources SET {assignments}, updated_at = ? WHERE id = ?",
            (*values, now_iso(), resource_id),
        )
    sync_area_groups()
    return get_resource(resource_id)


def delete_resource(resource_id: int) -> None:
    with db() as conn:
        conn.execute("DELETE FROM resources WHERE id = ?", (resource_id,))
    sync_area_groups()


def set_resource_status(resource_id: int, status_id: int) -> Optional[dict[str, Any]]:
    return update_resource(resource_id, {"statusId": int(status_id)})


def find_resource_by_tool_code(tool_code: str) -> Optional[dict[str, Any]]:
    for resource in list_resources():
        if resource_tool_code(resource).upper() == tool_code.upper():
            return resource
    return None


# ----------------------------- groups -----------------------------


def list_groups() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM groups ORDER BY id").fetchall()
    return [dict(row) for row in rows]


def get_group(group_id: int) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute("SELECT * FROM groups WHERE id = ?", (group_id,)).fetchone()
        if not row:
            return None
        users = [
            f"/Web/Services/Users/{r['user_id']}"
            for r in conn.execute(
                "SELECT user_id FROM group_users WHERE group_id = ? ORDER BY user_id",
                (group_id,),
            ).fetchall()
        ]
        permissions = [
            f"/Web/Services/Resources/{r['resource_id']}"
            for r in conn.execute(
                "SELECT resource_id FROM group_permissions WHERE group_id = ? ORDER BY resource_id",
                (group_id,),
            ).fetchall()
        ]
    return {
        "id": group_id,
        "name": row["name"],
        "isMembers": bool(row["is_members"]),
        "users": users,
        "permissions": permissions,
    }


def sync_area_groups() -> None:
    areas = {resource_area(r) for r in list_resources() if resource_area(r)}
    with db() as conn:
        for area in areas:
            conn.execute(
                "INSERT OR IGNORE INTO groups(name, is_members, created_at) VALUES (?, 0, ?)",
                (area, now_iso()),
            )
        rows = conn.execute(
            "SELECT id, name FROM groups WHERE is_members = 0"
        ).fetchall()
        for row in rows:
            if row["name"] not in areas:
                conn.execute("DELETE FROM groups WHERE id = ?", (row["id"],))


def set_group_users(group_id: int, user_ids: list[int]) -> None:
    with db() as conn:
        conn.execute("DELETE FROM group_users WHERE group_id = ?", (group_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO group_users(group_id, user_id) VALUES (?,?)",
            [(group_id, int(uid)) for uid in user_ids],
        )


def set_group_permissions(group_id: int, resource_ids: list[int]) -> None:
    with db() as conn:
        conn.execute("DELETE FROM group_permissions WHERE group_id = ?", (group_id,))
        conn.executemany(
            "INSERT OR IGNORE INTO group_permissions(group_id, resource_id) VALUES (?,?)",
            [(group_id, int(rid)) for rid in resource_ids],
        )


def ensure_members_group_id() -> int:
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM groups WHERE is_members = 1 ORDER BY id LIMIT 1"
        ).fetchone()
    return int(row["id"]) if row else 1


# ----------------------------- reservations -----------------------------


def _reservation_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    resource = get_resource(row["resource_id"])
    return {
        "id": row["id"],
        "referenceNumber": row["reference_number"],
        "reference_number": row["reference_number"],
        "reservationId": row["id"],
        "resourceId": row["resource_id"],
        "userId": row["user_id"],
        "userid": row["user_id"],
        "title": row["title"],
        "description": row["description"],
        "startDate": display_dt(row["start_time"]),
        "endDate": display_dt(row["end_time"]),
        "bufferedStartDate": display_dt(row["start_time"]),
        "bufferedEndDate": display_dt(row["end_time"]),
        "customAttributes": resource.get("customAttributes", []) if resource else [],
        "resource": resource,
        "reminder_sent": bool(row["reminder_sent"]),
        "reminderSent": bool(row["reminder_sent"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def get_reservation_by_ref(reference_number: str) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM reservations WHERE reference_number = ?", (reference_number,)
        ).fetchone()
    return _reservation_to_dict(row) if row else None


def get_reservation_by_id(reservation_id: int) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            "SELECT * FROM reservations WHERE id = ?", (reservation_id,)
        ).fetchone()
    return _reservation_to_dict(row) if row else None


def list_reservations(
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    user_id: Optional[int] = None,
    resource_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if start is not None:
        clauses.append("start_time >= ?")
        params.append(to_utc(start).isoformat())
    if end is not None:
        clauses.append("start_time <= ?")
        params.append(to_utc(end).isoformat())
    if user_id is not None:
        clauses.append("user_id = ?")
        params.append(user_id)
    if resource_id is not None:
        clauses.append("resource_id = ?")
        params.append(resource_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM reservations {where} ORDER BY start_time", params
        ).fetchall()
    return [_reservation_to_dict(row) for row in rows]


def _next_reference(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM reservations"
    ).fetchone()
    return f"R{int(row['next_id']):08d}"


def _overlaps(
    conn: sqlite3.Connection, resource_id: int, start: datetime, end: datetime
) -> bool:
    row = conn.execute(
        "SELECT 1 FROM reservations WHERE resource_id = ? AND "
        "start_time < ? AND end_time > ? LIMIT 1",
        (resource_id, to_utc(end).isoformat(), to_utc(start).isoformat()),
    ).fetchone()
    return row is not None


def create_reservation(
    user_id: int,
    resource_id: int,
    start: datetime,
    end: datetime,
    title: str,
    description: Optional[str] = None,
) -> dict[str, Any]:
    if end <= start:
        raise ValueError("endDateTime must be after startDateTime")
    ts = now_iso()
    with db() as conn:
        if _overlaps(conn, resource_id, start, end):
            raise ValueError(
                f"Resource {resource_id} already has a reservation in that time range"
            )
        ref = _next_reference(conn)
        cur = conn.execute(
            "INSERT INTO reservations(reference_number, user_id, resource_id, title, "
            "description, start_time, end_time, created_at, updated_at, reminder_sent, "
            "cancellation_notified) VALUES (?,?,?,?,?,?,?,?,?,0,0)",
            (
                ref,
                user_id,
                resource_id,
                title or "Reservation",
                description or "",
                to_utc(start).isoformat(),
                to_utc(end).isoformat(),
                ts,
                ts,
            ),
        )
        reservation_id = int(cur.lastrowid)
    return get_reservation_by_id(reservation_id)  # type: ignore[return-value]


def delete_reservation(reference_number: str) -> Optional[dict[str, Any]]:
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        return None
    with db() as conn:
        conn.execute(
            "DELETE FROM reservations WHERE reference_number = ?", (reference_number,)
        )
    return reservation


def mark_reminder_sent(reference_number: str) -> None:
    with db() as conn:
        conn.execute(
            "UPDATE reservations SET reminder_sent = 1, updated_at = ? WHERE reference_number = ?",
            (now_iso(), reference_number),
        )


def list_upcoming_reservations() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    return list_reservations(start=now)


def is_admin_user(user_id: int) -> bool:
    user = get_user(user_id)
    return bool(user and user.get("isAdmin"))


def is_automation_user(user_id: int) -> bool:
    return int(user_id) == int(get_config("booked/automation_user_id", 103))
