"""
Alert blueprint — /api/alert/*

Endpoints:
    POST /api/alert              — Trigger a new SOS alert
    GET  /api/alert/<alert_id>   — Get alert details
    GET  /api/alert/active       — List active alerts
    GET  /api/alert/history      — User's alert history
    PATCH /api/alert/<id>/ack    — Acknowledge an alert
    PATCH /api/alert/<id>/resolve — Resolve an alert
"""

import logging

from flask import Blueprint, request
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import limiter
from app.services import get_user_by_id
from app.services.alert_service import (
    AlertNotFoundError,
    AlertServiceError,
    InvalidTransitionError,
    acknowledge_alert,
    create_alert,
    get_active_alerts,
    get_alert_by_id,
    get_alerts_by_user,
    get_cached_active_alerts,
    resolve_alert,
)
from app.utils import validate_alert
from app.utils.responses import api_error, api_success

logger = logging.getLogger("women_safety.blueprints.alert")

alert_bp = Blueprint("alert", __name__)


# ── Helpers ──────────────────────────────────────────────────

def _safe_int_param(name: str, default: int, max_val: int | None = None) -> int:
    """Safely parse an integer query parameter, returning default on failure."""
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        val = int(raw)
        if max_val is not None:
            val = min(val, max_val)
        return max(val, 1)  # minimum 1
    except (ValueError, TypeError):
        return default


def _check_alert_access(alert, current_user_id: int) -> tuple | None:
    """
    Check if the current user can access/modify this alert.

    Returns None if authorised, or an error response tuple if not.
    Admins and responders can access any alert.
    Regular users can only access their own alerts.
    """
    user = get_user_by_id(current_user_id)
    if not user:
        return api_error("Unauthorized", "User not found.", 401)

    if user.role in ("admin", "responder"):
        return None  # admin/responder can access any alert

    if alert.user_id != current_user_id:
        return api_error(
            "Forbidden",
            "You can only access your own alerts.",
            403,
        )
    return None


# ── POST /api/alert ──────────────────────────────────────────

@alert_bp.route("", methods=["POST"])
@jwt_required()
@limiter.limit("10 per minute")
def trigger_alert():
    """
    Trigger a new SOS alert.

    Request body (JSON):
        {
            "latitude": 28.6139,
            "longitude": 77.2090,
            "description": "Being followed near metro station",
            "alert_type": "sos",
            "location_accuracy": 15.0
        }

    Response (201):
        {
            "success": true,
            "message": "Alert triggered. Help is on the way.",
            "data": { "alert": { ... } }
        }
    """
    user_id = int(get_jwt_identity())
    data = request.get_json(silent=True)

    is_valid, errors = validate_alert(data)
    if not is_valid:
        return api_error("Validation Error", "Invalid alert data.", 422, details=errors)

    try:
        alert = create_alert(
            user_id=user_id,
            latitude=data["latitude"],
            longitude=data["longitude"],
            description=data.get("description"),
            alert_type=data.get("alert_type", "sos"),
            location_accuracy=data.get("location_accuracy"),
        )
    except AlertServiceError as exc:
        return api_error("Alert Error", exc.message, exc.status_code)

    logger.info("Alert triggered: %s by user %d", alert.alert_id, user_id)

    return api_success(
        data={"alert": alert.to_dict()},
        message="Alert triggered. Help is on the way.",
        status_code=201,
    )


# ── GET /api/alert/active ────────────────────────────────────

@alert_bp.route("/active", methods=["GET"])
@jwt_required()
def list_active_alerts():
    """List all active (non-resolved) alerts. Tries Redis first, falls back to DB."""
    cached = get_cached_active_alerts()
    if cached:
        return api_success(data={"alerts": cached, "source": "cache"})

    alerts = get_active_alerts()
    return api_success(data={"alerts": [a.to_dict() for a in alerts], "source": "database"})


# ── GET /api/alert/history ───────────────────────────────────

@alert_bp.route("/history", methods=["GET"])
@jwt_required()
def alert_history():
    """Get the authenticated user's alert history."""
    user_id = int(get_jwt_identity())
    status_filter = request.args.get("status")
    limit = _safe_int_param("limit", default=50, max_val=200)

    alerts = get_alerts_by_user(user_id, status=status_filter, limit=limit)
    return api_success(data={"alerts": [a.to_dict() for a in alerts], "count": len(alerts)})


# ── GET /api/alert/<alert_id> ────────────────────────────────

@alert_bp.route("/<string:alert_id>", methods=["GET"])
@jwt_required()
def get_alert(alert_id):
    """Get details of a specific alert."""
    alert = get_alert_by_id(alert_id)
    if not alert:
        return api_error("Not Found", "Alert not found.", 404)

    # Authorization check (finding 10.1)
    current_user_id = int(get_jwt_identity())
    authz_error = _check_alert_access(alert, current_user_id)
    if authz_error:
        return authz_error

    return api_success(data={"alert": alert.to_dict()})


# ── PATCH /api/alert/<alert_id>/acknowledge ──────────────────

@alert_bp.route("/<string:alert_id>/acknowledge", methods=["PATCH"])
@jwt_required()
def ack_alert(alert_id):
    """Acknowledge an alert (transition from triggered -> acknowledged)."""
    current_user_id = int(get_jwt_identity())

    # Check alert exists first
    alert = get_alert_by_id(alert_id)
    if not alert:
        return api_error("Not Found", f"Alert '{alert_id}' not found.", 404)

    # Authorization check
    authz_error = _check_alert_access(alert, current_user_id)
    if authz_error:
        return authz_error

    actor = f"user:{current_user_id}"
    try:
        alert = acknowledge_alert(alert_id, actor=actor)
    except AlertNotFoundError as exc:
        return api_error("Not Found", exc.message, 404)
    except InvalidTransitionError as exc:
        return api_error("Invalid Transition", exc.message, exc.status_code)

    return api_success(data={"alert": alert.to_dict()}, message="Alert acknowledged.")


# ── PATCH /api/alert/<alert_id>/resolve ──────────────────────

@alert_bp.route("/<string:alert_id>/resolve", methods=["PATCH"])
@jwt_required()
def resolve(alert_id):
    """Resolve or dismiss an alert."""
    current_user_id = int(get_jwt_identity())

    # Check alert exists first
    alert = get_alert_by_id(alert_id)
    if not alert:
        return api_error("Not Found", f"Alert '{alert_id}' not found.", 404)

    # Authorization check
    authz_error = _check_alert_access(alert, current_user_id)
    if authz_error:
        return authz_error

    actor = f"user:{current_user_id}"
    data = request.get_json(silent=True) or {}
    is_false = data.get("false_alarm", False)

    try:
        alert = resolve_alert(alert_id, actor=actor, is_false_alarm=is_false)
    except AlertNotFoundError as exc:
        return api_error("Not Found", exc.message, 404)
    except InvalidTransitionError as exc:
        return api_error("Invalid Transition", exc.message, exc.status_code)

    msg = f"Alert {'dismissed as false alarm' if is_false else 'resolved'}."
    return api_success(data={"alert": alert.to_dict()}, message=msg)


# ── Blueprint error handler ─────────────────────────────────

@alert_bp.errorhandler(AlertServiceError)
def handle_alert_error(error):
    return api_error("Alert Error", error.message, error.status_code)
