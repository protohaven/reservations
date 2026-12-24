"""SQLite storage for reservations.

Only reservations are persisted. Resource data is held by
``backend.resource_cache`` and user identity is session-local; the fields
needed across sessions are stamped onto each reservation row.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

from flask import g

from .config import as_csv, get_config

TZ = ZoneInfo("America/New_York")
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


# References this service generates look like R00052572; Booked issues its own
# (a random hex id), so an R-prefixed reference is never a Booked one.
LOCAL_REFERENCE_PATTERN = r"R[0-9]+"
LOCAL_REFERENCE_GLOB = "R[0-9]*"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_number TEXT UNIQUE NOT NULL,
    user_id TEXT NOT NULL,
    user_email TEXT NOT NULL,
    user_name TEXT NOT NULL,
    user_roles TEXT NOT NULL DEFAULT '[]',
    resource_id INTEGER NOT NULL,
    resource_name TEXT NOT NULL,
    resource_area TEXT NOT NULL DEFAULT '',
    resource_tool_code TEXT NOT NULL DEFAULT '',
    resource_color TEXT,
    resource_custom_attributes TEXT NOT NULL DEFAULT '[]',
    title TEXT NOT NULL,
    description TEXT,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reminder_sent INTEGER NOT NULL DEFAULT 0,
    cancellation_notified INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'local',
    booked_reference TEXT
);

-- Local creations/edits/deletions waiting to be mirrored onto Booked. One
-- entry per reservation reference: the latest action wins.
CREATE TABLE IF NOT EXISTS booked_sync_outbox (
    reference_number TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    booked_reference TEXT,
    payload TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_reservations_start ON reservations(start_time);
CREATE INDEX IF NOT EXISTS idx_reservations_end ON reservations(end_time);
CREATE INDEX IF NOT EXISTS idx_reservations_resource ON reservations(resource_id);
CREATE INDEX IF NOT EXISTS idx_reservations_user ON reservations(user_id);
"""


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(reservations)").fetchall()
        }
        if "source" not in columns:
            conn.execute(
                "ALTER TABLE reservations ADD COLUMN source TEXT NOT NULL DEFAULT 'local'"
            )
        if "booked_reference" not in columns:
            conn.execute("ALTER TABLE reservations ADD COLUMN booked_reference TEXT")
        # Imported rows predate the column; their Booked reference is their own.
        # References this service generates itself (R00052572) are never Booked
        # references, so a local row must not be stamped with one.
        conn.execute(
            "UPDATE reservations SET booked_reference = reference_number "
            "WHERE source = 'booked' "
            "AND (booked_reference IS NULL OR booked_reference = '') "
            f"AND reference_number NOT GLOB '{LOCAL_REFERENCE_GLOB}'"
        )
        # Rows carrying one of our own references as a Booked one, or marked as
        # having come from Booked while holding such a reference, are local
        # bookings that never really reached Booked.
        repaired = [
            str(row["reference_number"])
            for row in conn.execute(
                "SELECT reference_number FROM reservations "
                f"WHERE reference_number GLOB '{LOCAL_REFERENCE_GLOB}' "
                "AND (source = 'booked' OR booked_reference = reference_number)"
            ).fetchall()
        ]
        if repaired:
            placeholders = ",".join("?" for _ in repaired)
            # Those links pointed at reservations that do not exist in Booked,
            # so the booking is local again and has to be pushed for real.
            conn.execute(
                "UPDATE reservations SET booked_reference = NULL, source = 'local', "
                f"updated_at = ? WHERE reference_number IN ({placeholders})",
                [now_iso(), *repaired],
            )
        outbox_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(booked_sync_outbox)").fetchall()
        }
        if "last_error" not in outbox_columns:
            conn.execute("ALTER TABLE booked_sync_outbox ADD COLUMN last_error TEXT")
    if repaired:
        _requeue_booked_references(repaired)


def _requeue_booked_references(references: list[str]) -> None:
    """Queue reservations whose bogus Booked link was just dropped for a push."""
    for reference in references:
        # Queued without a payload: the push builds it from the reservation, so
        # this module never has to know how a Booked payload is shaped.
        enqueue_booked_change(reference, "upsert")


def _snapshot_resource(row: sqlite3.Row) -> dict[str, Any]:
    # Historical reservations always return the resource details stamped at
    # booking time. The live resource cache may have changed since then.
    try:
        attrs = json.loads(row["resource_custom_attributes"] or "[]")
    except json.JSONDecodeError:
        attrs = []
    return {
        "resourceId": row["resource_id"],
        "id": row["resource_id"],
        "name": row["resource_name"],
        "statusId": 1,
        "status": "green",
        "statusText": "",
        "statusMessage": "",
        "scheduleId": get_config("booked/schedule_id", 1),
        "typeId": str(get_config("booked/tool_type_id", 1)),
        "location": None,
        "description": None,
        "color": row["resource_color"],
        "imageUrl": "",
        "historyUrl": "",
        "tutorialUrl": "",
        "allowMultiday": False,
        "requiresApproval": False,
        "maxConcurrentReservations": 1,
        "autoReleaseMinutes": None,
        "customAttributes": attrs,
        "area": row["resource_area"],
        "toolCode": row["resource_tool_code"],
        "clearanceCode": "",
    }


# Reservation rows come with their pending Booked outbox entry joined in, so the
# editor can say why a booking has not reached Booked yet.
_RESERVATION_SELECT = (
    "SELECT r.*, o.action AS sync_action, o.attempts AS sync_attempts, "
    "o.last_error AS sync_last_error, o.updated_at AS sync_updated_at "
    "FROM reservations r "
    "LEFT JOIN booked_sync_outbox o ON o.reference_number = r.reference_number"
)


def _booked_sync_state(row: sqlite3.Row) -> Optional[dict[str, Any]]:
    keys = row.keys()
    action = row["sync_action"] if "sync_action" in keys else None
    if not action:
        return None
    return {
        "action": action,
        "attempts": int(row["sync_attempts"] or 0) if "sync_attempts" in keys else 0,
        "lastError": (
            row["sync_last_error"]
            if "sync_last_error" in keys and row["sync_last_error"]
            else ""
        ),
        "updatedAt": row["sync_updated_at"] if "sync_updated_at" in keys else "",
    }


def _reservation_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    resource = _snapshot_resource(row)
    try:
        user_roles = json.loads(row["user_roles"] or "[]")
    except json.JSONDecodeError:
        user_roles = []
    raw_user_id = row["user_id"]
    public_user_id: str | int = (
        int(raw_user_id) if raw_user_id.isdigit() else raw_user_id
    )
    user = {
        "id": public_user_id,
        "userId": public_user_id,
        "email": row["user_email"],
        "emailAddress": row["user_email"],
        "name": row["user_name"],
        "firstName": row["user_name"].split(" ", 1)[0],
        "lastName": (
            row["user_name"].split(" ", 1)[1] if " " in row["user_name"] else ""
        ),
        "roles": user_roles,
        "isAdmin": bool(
            {str(r) for r in user_roles}.intersection(
                {str(r) for r in as_csv(get_config("auth/admin_roles"))}
            )
        ),
    }
    return {
        "id": row["id"],
        "referenceNumber": row["reference_number"],
        "reference_number": row["reference_number"],
        "reservationId": row["id"],
        "resourceId": row["resource_id"],
        "userId": public_user_id,
        "userid": public_user_id,
        "user": user,
        "userEmail": row["user_email"],
        "userName": row["user_name"],
        "userRoles": user_roles,
        "title": row["title"],
        "description": row["description"],
        "startDate": display_dt(row["start_time"]),
        "endDate": display_dt(row["end_time"]),
        "bufferedStartDate": display_dt(row["start_time"]),
        "bufferedEndDate": display_dt(row["end_time"]),
        "customAttributes": resource.get("customAttributes", []),
        "resource": resource,
        "resourceName": row["resource_name"],
        "resourceArea": row["resource_area"],
        "resourceToolCode": row["resource_tool_code"],
        "reminder_sent": bool(row["reminder_sent"]),
        "reminderSent": bool(row["reminder_sent"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
        "source": row["source"] if "source" in row.keys() else "local",
        "bookedReference": (
            row["booked_reference"]
            if "booked_reference" in row.keys() and row["booked_reference"]
            else None
        ),
        "bookedSync": _booked_sync_state(row),
    }


def get_reservation_by_ref(reference_number: str) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            f"{_RESERVATION_SELECT} WHERE r.reference_number = ?", (reference_number,)
        ).fetchone()
    return _reservation_to_dict(row) if row else None


def get_reservation_by_id(reservation_id: int) -> Optional[dict[str, Any]]:
    with db() as conn:
        row = conn.execute(
            f"{_RESERVATION_SELECT} WHERE r.id = ?", (reservation_id,)
        ).fetchone()
    return _reservation_to_dict(row) if row else None


def list_reservations(
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    user_id: Optional[str | int] = None,
    resource_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if start is not None:
        clauses.append("r.start_time >= ?")
        params.append(to_utc(start).isoformat())
    if end is not None:
        clauses.append("r.start_time <= ?")
        params.append(to_utc(end).isoformat())
    if user_id is not None:
        clauses.append("r.user_id = ?")
        params.append(str(user_id))
    if resource_id is not None:
        clauses.append("r.resource_id = ?")
        params.append(int(resource_id))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with db() as conn:
        rows = conn.execute(
            f"{_RESERVATION_SELECT} {where} ORDER BY r.start_time", params
        ).fetchall()
    return [_reservation_to_dict(row) for row in rows]


def _next_reference(conn: sqlite3.Connection) -> str:
    row = conn.execute(
        "SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM reservations"
    ).fetchone()
    return f"R{int(row['next_id']):08d}"


def _overlaps(
    conn: sqlite3.Connection,
    resource_id: int,
    start: datetime,
    end: datetime,
    exclude_reservation_id: Optional[int] = None,
) -> bool:
    query = (
        "SELECT 1 FROM reservations WHERE resource_id = ? AND "
        "start_time < ? AND end_time > ?"
    )
    params: list[Any] = [
        resource_id,
        to_utc(end).isoformat(),
        to_utc(start).isoformat(),
    ]
    if exclude_reservation_id is not None:
        query += " AND id != ?"
        params.append(exclude_reservation_id)
    query += " LIMIT 1"
    row = conn.execute(query, params).fetchone()
    return row is not None


def create_reservation(
    user: dict[str, Any],
    resource: dict[str, Any],
    start: datetime,
    end: datetime,
    *,
    title: str,
    description: Optional[str] = None,
    reference_number: Optional[str] = None,
) -> dict[str, Any]:
    if end <= start:
        raise ValueError("endDateTime must be after startDateTime")
    ts = now_iso()
    resource_id = int(resource["resourceId"])
    user_id = str(user.get("id") or user.get("sub") or user.get("email"))
    with db() as conn:
        if _overlaps(conn, resource_id, start, end):
            raise ValueError(
                f"Resource {resource_id} already has a reservation in that time range"
            )
        ref = (
            str(reference_number).strip() if reference_number else _next_reference(conn)
        )
        if (
            reference_number
            and conn.execute(
                "SELECT 1 FROM reservations WHERE reference_number = ?", (ref,)
            ).fetchone()
        ):
            raise ValueError(f"Reservation {ref} already exists")
        cur = conn.execute(
            "INSERT INTO reservations(reference_number, user_id, user_email, "
            "user_name, user_roles, resource_id, resource_name, resource_area, "
            "resource_tool_code, resource_color, resource_custom_attributes, "
            "title, description, start_time, end_time, created_at, updated_at, "
            "reminder_sent, cancellation_notified) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0)",
            (
                ref,
                user_id,
                str(user.get("email") or ""),
                str(user.get("name") or ""),
                json.dumps(list(user.get("roles") or [])),
                resource_id,
                str(resource.get("name") or ""),
                str(resource.get("area") or ""),
                str(resource.get("toolCode") or ""),
                resource.get("color"),
                json.dumps(resource.get("customAttributes") or []),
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


def update_reservation_group(
    reference_numbers: list[str],
    resources: list[dict[str, Any]],
    start: datetime,
    end: datetime,
    *,
    title: str,
    description: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Rewrite a group of reservations to ``resources`` at ``start``/``end``.

    The group is every record of a single booking (same owner, same time).
    Records whose resource is still selected are updated in place, records for
    deselected resources are deleted and newly selected resources get fresh
    reservations, all inside one transaction so a failure leaves the booking
    untouched.
    """
    if end <= start:
        raise ValueError("endDateTime must be after startDateTime")
    refs = [str(ref) for ref in reference_numbers if ref]
    if not refs:
        raise ValueError("Reservation not found")
    placeholders = ",".join("?" for _ in refs)
    ts = now_iso()
    start_iso = to_utc(start).isoformat()
    end_iso = to_utc(end).isoformat()
    updated_refs: list[str] = []
    with db() as conn:
        rows = conn.execute(
            f"SELECT * FROM reservations WHERE reference_number IN ({placeholders})",
            refs,
        ).fetchall()
        if not rows:
            return []
        owner = rows[0]
        by_resource = {int(row["resource_id"]): row for row in rows}
        selected_ids = {int(resource["resourceId"]) for resource in resources}
        for row in rows:
            if int(row["resource_id"]) not in selected_ids:
                conn.execute("DELETE FROM reservations WHERE id = ?", (row["id"],))
        for resource in resources:
            resource_id = int(resource["resourceId"])
            existing = by_resource.get(resource_id)
            if existing is not None:
                if _overlaps(
                    conn,
                    resource_id,
                    start,
                    end,
                    exclude_reservation_id=int(existing["id"]),
                ):
                    raise ValueError(
                        f"Resource {resource_id} already has a reservation "
                        "in that time range"
                    )
                conn.execute(
                    "UPDATE reservations SET resource_name = ?, resource_area = ?, "
                    "resource_tool_code = ?, resource_color = ?, "
                    "resource_custom_attributes = ?, title = ?, description = ?, "
                    "start_time = ?, end_time = ?, updated_at = ? WHERE id = ?",
                    (
                        str(resource.get("name") or ""),
                        str(resource.get("area") or ""),
                        str(resource.get("toolCode") or ""),
                        resource.get("color"),
                        json.dumps(resource.get("customAttributes") or []),
                        title or "Reservation",
                        description or "",
                        start_iso,
                        end_iso,
                        ts,
                        int(existing["id"]),
                    ),
                )
                updated_refs.append(str(existing["reference_number"]))
                continue
            if _overlaps(conn, resource_id, start, end):
                raise ValueError(
                    f"Resource {resource_id} already has a reservation in that time range"
                )
            ref = _next_reference(conn)
            conn.execute(
                "INSERT INTO reservations(reference_number, user_id, user_email, "
                "user_name, user_roles, resource_id, resource_name, resource_area, "
                "resource_tool_code, resource_color, resource_custom_attributes, "
                "title, description, start_time, end_time, created_at, updated_at, "
                "reminder_sent, cancellation_notified, source) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,?)",
                (
                    ref,
                    owner["user_id"],
                    owner["user_email"],
                    owner["user_name"],
                    owner["user_roles"],
                    resource_id,
                    str(resource.get("name") or ""),
                    str(resource.get("area") or ""),
                    str(resource.get("toolCode") or ""),
                    resource.get("color"),
                    json.dumps(resource.get("customAttributes") or []),
                    title or "Reservation",
                    description or "",
                    start_iso,
                    end_iso,
                    ts,
                    ts,
                    # A tool added while editing has not reached Booked yet,
                    # so it is a local reservation until the push succeeds.
                    "local",
                ),
            )
            updated_refs.append(ref)
    return [
        row
        for row in (get_reservation_by_ref(ref) for ref in updated_refs)
        if row is not None
    ]


def upsert_booked_reservation(record: dict[str, Any]) -> dict[str, Any]:
    """Insert or update a reservation imported from an external Booked API."""
    reference_number = str(record["referenceNumber"])
    start = parse_dt(record["startDateTime"])
    end = parse_dt(record["endDateTime"])
    if not start or not end:
        raise ValueError("Booked reservation is missing start/end time")
    if end <= start:
        raise ValueError("Booked reservation end must be after start")
    ts = now_iso()
    remote_reference = reference_number
    with db() as conn:
        # A reservation this service pushed to Booked under a different remote
        # reference is updated in place rather than duplicated.
        linked = conn.execute(
            "SELECT reference_number FROM reservations "
            "WHERE booked_reference = ? AND reference_number != ?",
            (remote_reference, reference_number),
        ).fetchone()
        if linked is not None:
            reference_number = str(linked["reference_number"])
        conn.execute(
            "INSERT INTO reservations(reference_number, user_id, user_email, "
            "user_name, user_roles, resource_id, resource_name, resource_area, "
            "resource_tool_code, resource_color, resource_custom_attributes, "
            "title, description, start_time, end_time, created_at, updated_at, "
            "reminder_sent, cancellation_notified, source, booked_reference) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,0,'booked',?) "
            "ON CONFLICT(reference_number) DO UPDATE SET "
            "user_id=excluded.user_id, user_email=excluded.user_email, "
            "user_name=excluded.user_name, user_roles=excluded.user_roles, "
            "resource_id=excluded.resource_id, resource_name=excluded.resource_name, "
            "resource_area=excluded.resource_area, "
            "resource_tool_code=excluded.resource_tool_code, "
            "resource_color=excluded.resource_color, "
            "resource_custom_attributes=excluded.resource_custom_attributes, "
            "title=excluded.title, description=excluded.description, "
            "start_time=excluded.start_time, end_time=excluded.end_time, "
            "updated_at=excluded.updated_at, source='booked', "
            "booked_reference=excluded.booked_reference",
            (
                reference_number,
                str(record.get("userId") or ""),
                str(record.get("userEmail") or ""),
                str(record.get("userName") or ""),
                json.dumps(list(record.get("userRoles") or [])),
                int(record.get("resourceId") or 0),
                str(record.get("resourceName") or ""),
                str(record.get("resourceArea") or ""),
                str(record.get("resourceToolCode") or ""),
                record.get("resourceColor"),
                json.dumps(record.get("resourceCustomAttributes") or []),
                str(record.get("title") or "Reservation"),
                str(record.get("description") or ""),
                to_utc(start).isoformat(),
                to_utc(end).isoformat(),
                ts,
                ts,
                remote_reference,
            ),
        )
    return get_reservation_by_ref(reference_number)  # type: ignore[return-value]


def delete_stale_booked_reservations(
    start: datetime, end: datetime, keep_references: set[str]
) -> int:
    """Delete imported Booked reservations in a window that are no longer present."""
    start_utc = to_utc(start).isoformat()
    end_utc = to_utc(end).isoformat()
    with db() as conn:
        rows = conn.execute(
            "SELECT reference_number, booked_reference FROM reservations "
            "WHERE source = 'booked' AND start_time >= ? AND start_time <= ?",
            (start_utc, end_utc),
        ).fetchall()
        stale = [
            row["reference_number"]
            for row in rows
            if str(row["booked_reference"] or row["reference_number"])
            not in keep_references
        ]
        if stale:
            placeholders = ",".join("?" for _ in stale)
            conn.execute(
                f"DELETE FROM reservations WHERE reference_number IN ({placeholders})",
                stale,
            )
    return len(stale)


def delete_reservation(reference_number: str) -> Optional[dict[str, Any]]:
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        return None
    with db() as conn:
        conn.execute(
            "DELETE FROM reservations WHERE reference_number = ?", (reference_number,)
        )
    return reservation


def set_booked_reference(reference_number: str, booked_reference: str) -> None:
    """Remember the reference Booked assigned to a reservation pushed from here."""
    with db() as conn:
        conn.execute(
            "UPDATE reservations SET booked_reference = ?, updated_at = ? "
            "WHERE reference_number = ?",
            (str(booked_reference), now_iso(), reference_number),
        )


def enqueue_booked_change(
    reference_number: str,
    action: str,
    *,
    payload: Optional[str] = None,
    booked_reference: Optional[str] = None,
) -> None:
    """Queue a local reservation change to be mirrored onto Booked.

    One row per reservation: a newer change replaces whatever was pending for
    it (for example a create followed by a delete only needs the delete).
    """
    ts = now_iso()
    with db() as conn:
        conn.execute(
            "INSERT INTO booked_sync_outbox(reference_number, action, "
            "booked_reference, payload, attempts, last_error, created_at, "
            "updated_at) VALUES (?,?,?,?,0,NULL,?,?) "
            "ON CONFLICT(reference_number) DO UPDATE SET "
            "action=excluded.action, "
            "booked_reference=COALESCE(excluded.booked_reference, "
            "booked_sync_outbox.booked_reference), "
            "payload=excluded.payload, attempts=0, last_error=NULL, "
            "updated_at=excluded.updated_at",
            (
                str(reference_number),
                str(action),
                str(booked_reference) if booked_reference else None,
                payload,
                ts,
                ts,
            ),
        )


def list_booked_changes() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM booked_sync_outbox ORDER BY created_at, reference_number"
        ).fetchall()
    return [dict(row) for row in rows]


def delete_booked_change(reference_number: str) -> None:
    with db() as conn:
        conn.execute(
            "DELETE FROM booked_sync_outbox WHERE reference_number = ?",
            (str(reference_number),),
        )


def bump_booked_change_attempts(
    reference_number: str, error: Optional[str] = None
) -> None:
    """Count a failed push and keep its error so the editor can explain it."""
    with db() as conn:
        conn.execute(
            "UPDATE booked_sync_outbox SET attempts = attempts + 1, "
            "last_error = ?, updated_at = ? WHERE reference_number = ?",
            (
                str(error)[:500] if error else None,
                now_iso(),
                str(reference_number),
            ),
        )


def mark_reminder_sent(reference_number: str) -> None:
    with db() as conn:
        conn.execute(
            "UPDATE reservations SET reminder_sent = 1, updated_at = ? "
            "WHERE reference_number = ?",
            (now_iso(), reference_number),
        )


def list_upcoming_reservations() -> list[dict[str, Any]]:
    now = datetime.now(UTC)
    return list_reservations(start=now)
