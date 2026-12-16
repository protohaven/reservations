"""Session-authenticated API for the Svelte frontend."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from flask import Blueprint, jsonify, request

from .auth import admin_required, current_user, login_required
from .db import get_resource, list_reservations, list_resources, parse_dt, set_resource_status
from .notifications import notify_cancellation
from .services import (
    LimitError,
    can_bypass_limits,
    grouped_resources,
    make_reservations,
    validate_reservation_input,
)

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    return jsonify({"ok": True})


@bp.get("/resources")
@login_required
def resources():
    return jsonify({"resources": list_resources()})


@bp.get("/areas")
@login_required
def areas():
    grouped = grouped_resources()
    return jsonify(
        {
            "areas": [
                {
                    "name": area,
                    "resources": resources,
                }
                for area, resources in grouped.items()
            ]
        }
    )


@bp.get("/reservations")
@login_required
def reservations():
    start = parse_dt(request.args.get("start"))
    end = parse_dt(request.args.get("end"))
    only_mine = request.args.get("mine", "1") == "1"
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    user_id = None
    if only_mine and not user.get("isAdmin"):
        user_id = int(user["id"])
    elif only_mine:
        user_id = int(user["id"])
    rows = list_reservations(start=start, end=end, user_id=user_id)
    # Enrich rows with user email for admin list views.
    from .db import get_user

    for row in rows:
        row_user = get_user(int(row["userId"]))
        row["user"] = row_user
        resource = get_resource(int(row["resourceId"]))
        row["resource"] = resource
    return jsonify({"reservations": rows})


@bp.post("/reservations")
@login_required
def create_reservation():
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    data = request.get_json(silent=True) or {}
    try:
        resource_ids, start, end = validate_reservation_input(data)
        created = make_reservations(
            user_id=int(user["id"]),
            resource_ids=resource_ids,
            start=start,
            end=end,
            title=str(data.get("title") or "Reservation"),
            description=str(data.get("description") or ""),
            bypass_limits=can_bypass_limits(int(user["id"])),
        )
    except LimitError as exc:
        return jsonify({"error": str(exc)}), 409
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"reservations": created})


@bp.delete("/reservations/<reference_number>")
@login_required
def cancel_reservation(reference_number: str):
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    from .db import delete_reservation, get_reservation_by_ref

    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        return jsonify({"error": "Reservation not found"}), 404
    if not user.get("isAdmin") and int(user["id"]) != int(reservation["userId"]):
        return jsonify({"error": "You can only cancel your own reservations"}), 403
    deleted = delete_reservation(reference_number)
    if deleted:
        notify_cancellation(deleted, actor=user)
    return jsonify({"ok": True})


@bp.post("/admin/resources/<int:resource_id>/status")
@admin_required
def admin_resource_status(resource_id: int):
    data = request.get_json(silent=True) or {}
    available = bool(data.get("available"))
    resource = set_resource_status(resource_id, 1 if available else 2)
    if not resource:
        return jsonify({"error": "Resource not found"}), 404
    return jsonify({"resource": resource})
