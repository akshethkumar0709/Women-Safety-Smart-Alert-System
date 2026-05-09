"""
Session blueprint — bridges JWT API auth with Flask session for templates.

The frontend JS authenticates via the /api/auth/* endpoints and gets JWT tokens.
This blueprint allows the JS to sync the user data into Flask's server-side
session so Jinja2 templates can render auth-aware UI (navbar, guards).

SECURITY: The /set endpoint now requires a valid JWT and fetches user data
from the database — it no longer trusts client-supplied user data.
"""

import logging

from flask import Blueprint, jsonify, request, session
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.services import get_user_by_id

logger = logging.getLogger("women_safety.blueprints.session")

session_bp = Blueprint("session", __name__)


@session_bp.route("/set", methods=["POST"])
@jwt_required()
def set_session():
    """
    Store user info and access token in Flask session.

    Called by auth.js after successful login/register.
    Requires a valid JWT — user data is fetched from DB,
    NOT from the client payload (prevents role injection).

    Headers:
        Authorization: Bearer <access_token>

    Body:
        { "access_token": "eyJ..." }
    """
    current_user_id = int(get_jwt_identity())
    user = get_user_by_id(current_user_id)

    if not user:
        return jsonify(success=False, message="User not found"), 404

    if not user.is_active:
        return jsonify(success=False, message="Account disabled"), 403

    # Store DB-sourced user data (never trust client payload for role/identity)
    session["user"] = user.to_dict()

    # Store the access token from the request body (for API calls from templates)
    data = request.get_json(silent=True) or {}
    session["access_token"] = data.get("access_token", "")
    session.permanent = True

    logger.debug("Session set for user_id=%d", current_user_id)
    return jsonify(success=True), 200


@session_bp.route("/clear", methods=["POST"])
def clear_session():
    """Clear Flask session (called on logout)."""
    session.clear()
    return jsonify(success=True), 200
