"""Booked Scheduler-compatible API used by api.protohaven.org.

Resource data is resolved from the in-memory Airtable resource cache. User and
group data is intentionally not persisted; endpoints that Booked clients expect
are retained as compatibility no-ops or derived views.
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, abort, jsonify, request

from .config import as_bool, get_config
from .db import delete_reservation, get_reservation_by_ref, list_reservations, parse_dt
from .notifications import notify_cancellation
from .resource_cache import cache as resource_cache
from .services import make_reservations, validate_reservation_input

bp = Blueprint("booked_api", __name__)


def _check_api_key() -> None:
    expected_id = get_config("booked/id")
    expected_key = get_config("booked/key")
    if as_bool(get_config("auth/dev_mode"), default=False):
        # Dev mode permits unauthenticated Booked API access.
        return
    if not expected_id or not expected_key:
        abort(503, "Booked API credentials are not configured")
    supplied_id = request.headers.get("X-Booked-ApiId")
    supplied_key = request.headers.get("X-Booked-ApiKey")
    if supplied_id != str(expected_id) or supplied_key != str(expected_key):
        abort(401, "Invalid Booked API credentials")


@bp.before_request
def protect_booked_api():
    _check_api_key()


# --------------------------- Resources ---------------------------


@bp.route("/Resources/", methods=["GET"])
def resources_index():
    return jsonify(
        {"resources": resource_cache.list_resources(), "links": [], "message": None}
    )


@bp.route("/Resources/Groups", methods=["GET"])
def resources_groups():
    return jsonify({"groups": resource_cache.groups(), "links": [], "message": None})


@bp.route("/Resources/<int:resource_id>", methods=["GET"])
def resource_detail(resource_id: int):
    resource = resource_cache.get_resource(resource_id)
    if not resource:
        abort(404)
    return jsonify(resource)


@bp.route("/Resources/<int:resource_id>", methods=["POST"])
def resource_update(resource_id: int):
    data = request.get_json(silent=True) or {}
    current = resource_cache.get_resource(resource_id)
    if not current:
        abort(404)
    merged = {**current, **data}
    merged["resourceId"] = resource_id
    resource = resource_cache.upsert_resource(merged)
    return jsonify(resource)


@bp.route("/Resources/<int:resource_id>", methods=["DELETE"])
def resource_delete(resource_id: int):
    resource_cache.delete_resource(resource_id)
    return jsonify({"message": "Resource deleted"})


@bp.route("/Resources/", methods=["POST"])
def resources_create():
    data = request.get_json(silent=True) or {}
    resource = resource_cache.upsert_resource(data)
    return jsonify(resource)


# --------------------------- Reservations ---------------------------


@bp.route("/Reservations/", methods=["GET"])
def reservations_index():
    start = parse_dt(request.args.get("startDateTime"))
    end = parse_dt(request.args.get("endDateTime"))
    user_id = request.args.get("userId")
    resource_id = request.args.get("resourceId")
    reservations = list_reservations(
        start=start,
        end=end,
        user_id=str(user_id) if user_id else None,
        resource_id=int(resource_id) if resource_id else None,
    )
    return jsonify(
        {
            "reservations": reservations,
            "startDateTime": request.args.get("startDateTime"),
            "endDateTime": request.args.get("endDateTime"),
            "links": [],
            "message": None,
        }
    )


def _automation_user(data: dict[str, Any]) -> dict[str, Any]:
    user_id = str(data.get("userId") or get_config("booked/automation_user_id", 103))
    if user_id == str(get_config("booked/automation_user_id", 103)):
        return {
            "id": user_id,
            "sub": user_id,
            "email": "system@protohaven.org",
            "name": "System Reservations",
            "roles": ["Automation"],
            "isAdmin": True,
        }
    return {
        "id": user_id,
        "sub": user_id,
        "email": data.get("email") or f"{user_id}@booked.local",
        "name": data.get("name") or "Booked API User",
        "roles": list(data.get("roles") or []),
        "isAdmin": True,
    }


@bp.route("/Reservations/", methods=["POST"])
def reservations_create():
    data = request.get_json(silent=True) or {}
    try:
        resources, start, end = validate_reservation_input(data)
    except (ValueError, TypeError) as exc:
        return jsonify({"errors": [str(exc)], "message": str(exc)}), 400

    try:
        reservations = make_reservations(
            user=_automation_user(data),
            resources=resources,
            start=start,
            end=end,
            title=str(data.get("title") or "Reservation"),
            description=str(data.get("description") or ""),
            bypass_limits=True,  # Booked API is a trusted automation/admin surface.
        )
    except (ValueError, RuntimeError) as exc:
        return jsonify({"errors": [str(exc)], "message": str(exc)}), 400

    if len(reservations) == 1:
        return jsonify(reservations[0])
    return jsonify(
        {
            "reservations": reservations,
            "referenceNumbers": [r["referenceNumber"] for r in reservations],
            "message": None,
        }
    )


@bp.route("/Reservations/<reference_number>", methods=["GET"])
def reservation_detail(reference_number: str):
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        abort(404)
    return jsonify(reservation)


@bp.route("/Reservations/<reference_number>", methods=["DELETE"])
def reservation_delete(reference_number: str):
    deleted = delete_reservation(reference_number)
    if not deleted:
        abort(404)
    notify_cancellation(deleted)
    return jsonify({"message": "Reservation deleted"})


# --------------------------- Users (session-only; no storage) ---------------------------


@bp.route("/Users/", methods=["GET"])
def users_index():
    return jsonify({"users": [], "links": [], "message": None})


@bp.route("/Users/", methods=["POST"])
def users_create():
    return jsonify(
        {
            "errors": ["User storage is disabled; users are session-local"],
            "message": "User storage is disabled",
        }
    )


@bp.route("/Users/<int:user_id>", methods=["GET"])
def user_detail(user_id: int):
    del user_id
    abort(404, "User storage is disabled")


@bp.route("/Users/<int:user_id>", methods=["POST"])
def user_update(user_id: int):
    del user_id
    return jsonify({"message": "User storage is disabled"})


@bp.route("/Users/<int:user_id>", methods=["DELETE"])
def user_delete(user_id: int):
    del user_id
    return jsonify({"message": "User storage is disabled"})


# --------------------------- Groups (derived from resource cache) ---------------------------


@bp.route("/Groups/<int:group_id>", methods=["GET"])
def group_detail(group_id: int):
    group = resource_cache.group(group_id)
    if not group:
        abort(404)
    return jsonify(group)


@bp.route("/Groups/<int:group_id>/Permissions", methods=["POST"])
def group_permissions_update(group_id: int):
    # Permissions are derived from the resource cache; no persistent group data.
    group = resource_cache.group(group_id)
    if not group:
        abort(404)
    return jsonify(group)


@bp.route("/Groups/<int:group_id>/Users", methods=["POST"])
def group_users_update(group_id: int):
    # Users are session-local; no persistent group membership exists.
    group = resource_cache.group(group_id)
    if not group:
        abort(404)
    return jsonify(group)
