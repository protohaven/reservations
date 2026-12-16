"""Booked Scheduler-compatible API used by api.protohaven.org."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from flask import Blueprint, abort, jsonify, request

from .config import as_bool, get_config
from .db import (
    create_booked_user,
    create_resource,
    delete_resource,
    delete_user,
    get_group,
    get_resource,
    get_reservation_by_ref,
    list_groups,
    list_reservations,
    list_resources,
    list_users,
    parse_dt,
    update_booked_user,
    update_resource,
)
from .db import (
    set_group_permissions,
    set_group_users,
    sync_area_groups,
)
from .notifications import notify_cancellation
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


def _resource_response(resource: dict[str, Any]):
    return jsonify(resource)


def _reservation_payload(reservation: dict[str, Any]) -> dict[str, Any]:
    return reservation


# --------------------------- Resources ---------------------------

@bp.route("/Resources/", methods=["GET"])
def resources_index():
    sync_area_groups()
    return jsonify({"resources": list_resources(), "links": [], "message": None})


@bp.route("/Resources/Groups", methods=["GET"])
def resources_groups():
    sync_area_groups()
    groups = list_groups()
    return jsonify({"groups": groups, "links": [], "message": None})


@bp.route("/Resources/<int:resource_id>", methods=["GET"])
def resource_detail(resource_id: int):
    resource = get_resource(resource_id)
    if not resource:
        abort(404)
    return _resource_response(resource)


@bp.route("/Resources/<int:resource_id>", methods=["POST"])
def resource_update(resource_id: int):
    data = request.get_json(silent=True) or {}
    resource = update_resource(resource_id, data)
    if not resource:
        abort(404)
    return _resource_response(resource)


@bp.route("/Resources/<int:resource_id>", methods=["DELETE"])
def resource_delete(resource_id: int):
    delete_resource(resource_id)
    return jsonify({"message": "Resource deleted"})


@bp.route("/Resources/", methods=["POST"])
def resources_create():
    data = request.get_json(silent=True) or {}
    resource = create_resource(data)
    return _resource_response(resource)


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
        user_id=int(user_id) if user_id else None,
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


@bp.route("/Reservations/", methods=["POST"])
def reservations_create():
    data = request.get_json(silent=True) or {}
    try:
        resource_ids, start, end = validate_reservation_input(data)
    except (ValueError, TypeError) as exc:
        return jsonify({"errors": [str(exc)], "message": str(exc)}), 400

    # Booked API clients may act as the configured automation user.
    actor_id = int(data.get("userId") or get_config("booked/automation_user_id", 103))

    try:
        reservations = make_reservations(
            user_id=actor_id,
            resource_ids=resource_ids,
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
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        abort(404)
    from .db import delete_reservation

    deleted = delete_reservation(reference_number)
    if deleted:
        notify_cancellation(deleted)
    return jsonify({"message": "Reservation deleted"})


# --------------------------- Users ---------------------------

@bp.route("/Users/", methods=["GET"])
def users_index():
    return jsonify({"users": list_users(), "links": [], "message": None})


@bp.route("/Users/", methods=["POST"])
def users_create():
    data = request.get_json(silent=True) or {}
    user_id, errors = create_booked_user(data)
    if errors:
        return jsonify({"errors": errors, "message": "; ".join(errors)})
    return jsonify({"userId": user_id, "message": None})


@bp.route("/Users/<int:user_id>", methods=["GET"])
def user_detail(user_id: int):
    from .db import get_user

    user = get_user(user_id)
    if not user:
        abort(404)
    return jsonify(user)


@bp.route("/Users/<int:user_id>", methods=["POST"])
def user_update(user_id: int):
    data = request.get_json(silent=True) or {}
    update_booked_user(user_id, data)
    from .db import get_user

    user = get_user(user_id)
    if not user:
        abort(404)
    return jsonify(user)


@bp.route("/Users/<int:user_id>", methods=["DELETE"])
def user_delete(user_id: int):
    delete_user(user_id)
    return jsonify({"message": "User deleted"})


# --------------------------- Groups ---------------------------

@bp.route("/Groups/<int:group_id>", methods=["GET"])
def group_detail(group_id: int):
    group = get_group(group_id)
    if not group:
        abort(404)
    return jsonify(group)


@bp.route("/Groups/<int:group_id>/Permissions", methods=["POST"])
def group_permissions_update(group_id: int):
    data = request.get_json(silent=True) or {}
    permissions = data.get("permissions") or []
    set_group_permissions(group_id, [int(p) for p in permissions])
    return jsonify(get_group(group_id))


@bp.route("/Groups/<int:group_id>/Users", methods=["POST"])
def group_users_update(group_id: int):
    data = request.get_json(silent=True) or {}
    user_ids = data.get("userIds") or []
    set_group_users(group_id, [int(uid) for uid in user_ids])
    return jsonify(get_group(group_id))
