"""Session-authenticated API for the Svelte frontend."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from .auth import current_user, login_required
from .booked_sync import mirror_reservations_to_booked
from .db import delete_reservation, get_reservation_by_ref, list_reservations, parse_dt
from .notifications import notify_cancellation
from .resource_cache import cache as resource_cache
from .services import (
    LimitError,
    area_color,
    can_bypass_limits,
    grouped_resources,
    make_reservations,
    update_reservation,
    user_limit_summary,
    validate_reservation_input,
)

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    return jsonify({"ok": True})


@bp.get("/resources")
@login_required
def resources():
    return jsonify({"resources": resource_cache.list_resources()})


@bp.get("/areas")
@login_required
def areas():
    grouped = grouped_resources()
    return jsonify(
        {
            "areas": [
                {
                    "name": area,
                    "color": area_color(resources),
                    "resources": resources,
                }
                for area, resources in grouped.items()
            ]
        }
    )


@bp.get("/limits")
@login_required
def limits():
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    return jsonify({"limits": user_limit_summary(user)})


@bp.get("/reservations")
@login_required
def reservations():
    start = parse_dt(request.args.get("start"))
    end = parse_dt(request.args.get("end"))
    only_mine = request.args.get("mine", "1") == "1"
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    viewer_id = str(user.get("id") or user.get("sub") or "")
    rows = list_reservations(
        start=start, end=end, user_id=viewer_id if only_mine else None
    )
    if not user.get("isAdmin"):
        rows = [_without_owner_pii(row, user) for row in rows]
    return jsonify({"reservations": rows})


def _is_own_reservation(row: dict, viewer: dict) -> bool:
    """Whether ``row`` belongs to the signed-in ``viewer``."""
    viewer_id = str(viewer.get("id") or viewer.get("sub") or "")
    user = row.get("user") or {}
    owner_id = str(row.get("userId") or user.get("id") or "")
    if viewer_id and owner_id and viewer_id == owner_id:
        return True
    # Imported bookings carry the Booked user id rather than the OIDC id, so
    # fall back to the email address when both sides have one.
    viewer_email = str(viewer.get("email") or "").strip().lower()
    owner_email = str(row.get("userEmail") or user.get("email") or "").strip().lower()
    return bool(viewer_email) and viewer_email == owner_email


def _without_owner_pii(row: dict, viewer: dict) -> dict:
    """Hide another member's details from a non-admin viewer.

    Everybody's bookings stay on the calendar (so members can see when a tool
    is busy), but the owner's name, email and free-text title/description are
    only shown to admins and to the owner themselves. The owner id is kept so
    the UI can still tell the viewer's own bookings apart.
    """
    if _is_own_reservation(row, viewer):
        return row
    user = dict(row.get("user") or {})
    user.update(
        {
            "email": "",
            "emailAddress": "",
            "name": "",
            "firstName": "",
            "lastName": "",
        }
    )
    return {
        **row,
        "user": user,
        "userName": "",
        "userEmail": "",
        # Non-admin bookings store the owner's name as their title, so the
        # title is replaced with the generic placeholder the UI already treats
        # as "show the tool instead".
        "title": "Reservation",
        "description": "",
    }


@bp.post("/reservations")
@login_required
def create_reservation():
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    data = request.get_json(silent=True) or {}
    try:
        selected_resources, start, end = validate_reservation_input(data)
        if user.get("isAdmin"):
            title = str(data.get("title") or "Reservation")
            description = str(data.get("description") or "")
        else:
            title = str(user.get("name") or user.get("email") or "Reservation")
            description = ""
        created = make_reservations(
            user=user,
            resources=selected_resources,
            start=start,
            end=end,
            title=title,
            description=description,
            bypass_limits=can_bypass_limits(user),
        )
    except LimitError as exc:
        return jsonify({"error": str(exc)}), 409
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    # Mirror the booking onto Booked (queued for retry if Booked is down).
    mirror_reservations_to_booked(upserts=created)
    return jsonify({"reservations": created})


@bp.patch("/reservations/<reference_number>")
@login_required
def edit_reservation(reference_number: str):
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    data = request.get_json(silent=True) or {}
    try:
        updated = update_reservation(reference_number, user, data)
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except LimitError as exc:
        return jsonify({"error": str(exc)}), 409
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    # Editing a multi-tool booking returns every record it aggregates with;
    # `reservation` stays for callers that only expect the primary record.
    return jsonify({"reservation": updated[0], "reservations": updated})


@bp.delete("/reservations/<reference_number>")
@login_required
def cancel_reservation(reference_number: str):
    user = current_user()
    if not user:
        return jsonify({"error": "authentication required"}), 401
    reservation = get_reservation_by_ref(reference_number)
    if not reservation:
        return jsonify({"error": "Reservation not found"}), 404
    actor_id = str(user.get("id") or user.get("sub") or "")
    if not user.get("isAdmin") and actor_id != str(reservation["userId"]):
        return jsonify({"error": "You can only cancel your own reservations"}), 403
    deleted = delete_reservation(reference_number)
    if deleted:
        mirror_reservations_to_booked(deletes=[deleted])
        notify_cancellation(deleted, actor=user)
    return jsonify({"ok": True})
