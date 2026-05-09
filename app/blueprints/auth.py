"""
Authentication blueprint — /api/auth/*

Endpoints:
    POST /api/auth/register  — Create a new user account
    POST /api/auth/login     — Authenticate and receive JWT tokens
    POST /api/auth/logout    — Revoke the current JWT token
    POST /api/auth/refresh   — Refresh an expired access token
    GET  /api/auth/me        — Get the current user's profile
"""

import logging

from flask import Blueprint, request
from flask_jwt_extended import (
    create_access_token,
    create_refresh_token,
    get_jwt,
    get_jwt_identity,
    jwt_required,
)

from app.extensions import add_token_to_blocklist, limiter
from app.services import (
    AccountDisabledError,
    AuthServiceError,
    DuplicateEmailError,
    InvalidCredentialsError,
    authenticate_user,
    get_user_by_id,
    register_user,
)
from app.utils import validate_login, validate_registration
from app.utils.responses import api_error, api_success

logger = logging.getLogger("women_safety.blueprints.auth")

auth_bp = Blueprint("auth", __name__)


# ── POST /api/auth/register ─────────────────────────────────


@auth_bp.route("/register", methods=["POST"])
@limiter.limit("5 per minute")  # prevent registration spam
def register():
    """
    Register a new user account.

    Request body (JSON):
        {
            "name": "Priya Sharma",
            "email": "priya@example.com",
            "password": "SecureP@ss1",
            "phone": "+919876543210"   // optional
        }

    Success response (201):
        {
            "success": true,
            "message": "Account created successfully.",
            "data": {
                "user": { ... },
                "access_token": "eyJ...",
                "refresh_token": "eyJ..."
            }
        }
    """
    data = request.get_json(silent=True)

    # ── Validation ──
    is_valid, errors = validate_registration(data)
    if not is_valid:
        return api_error(
            "Validation Error",
            "One or more fields are invalid.",
            422,
            details=errors,
        )

    try:
        user = register_user(
            name=data["name"],
            email=data["email"],
            password=data["password"],
            phone=data.get("phone"),
        )
    except DuplicateEmailError as exc:
        return api_error("Conflict", exc.message, exc.status_code)

    # Generate tokens immediately so the user doesn't have to log in again
    access_token = create_access_token(identity=str(user.id))
    refresh_token = create_refresh_token(identity=str(user.id))

    logger.info("Registration successful: user_id=%d", user.id)

    return api_success(
        data={
            "user": user.to_dict(),
            "access_token": access_token,
            "refresh_token": refresh_token,
        },
        message="Account created successfully.",
        status_code=201,
    )


# ── POST /api/auth/login ────────────────────────────────────


@auth_bp.route("/login", methods=["POST"])
@limiter.limit("10 per minute")  # brute-force protection
def login():
    """
    Authenticate a user and return JWT tokens.

    Request body (JSON):
        {
            "email": "priya@example.com",
            "password": "SecureP@ss1"
        }

    Success response (200):
        {
            "success": true,
            "message": "Login successful.",
            "data": {
                "user": { ... },
                "access_token": "eyJ...",
                "refresh_token": "eyJ..."
            }
        }
    """
    data = request.get_json(silent=True)

    # ── Validation ──
    is_valid, errors = validate_login(data)
    if not is_valid:
        return api_error(
            "Validation Error",
            "One or more fields are invalid.",
            422,
            details=errors,
        )

    try:
        user = authenticate_user(
            email=data["email"],
            password=data["password"],
        )
    except InvalidCredentialsError as exc:
        return api_error("Authentication Failed", exc.message, exc.status_code)
    except AccountDisabledError as exc:
        return api_error("Account Disabled", exc.message, exc.status_code)

    access_token = create_access_token(identity=str(user.id))
    refresh_token = create_refresh_token(identity=str(user.id))

    logger.info("Login successful: user_id=%d", user.id)

    return api_success(
        data={
            "user": user.to_dict(),
            "access_token": access_token,
            "refresh_token": refresh_token,
        },
        message="Login successful.",
    )


# ── POST /api/auth/logout ───────────────────────────────────


@auth_bp.route("/logout", methods=["POST"])
@jwt_required()
def logout():
    """
    Revoke the current JWT access token.

    The token's jti (JWT ID) is added to a blocklist so it
    cannot be reused, even before its natural expiry.

    Headers:
        Authorization: Bearer <access_token>

    Success response (200):
        {
            "success": true,
            "message": "Successfully logged out."
        }
    """
    jwt_data = get_jwt()
    jti = jwt_data["jti"]
    # Use the token's remaining TTL for blocklist entry
    exp_timestamp = jwt_data.get("exp", 0)
    from datetime import datetime, timezone
    remaining = max(int(exp_timestamp - datetime.now(timezone.utc).timestamp()), 0)
    add_token_to_blocklist(jti, ttl_seconds=remaining or 1800)

    logger.info("Logout: user_id=%s, jti=%s", get_jwt_identity(), jti)
    return api_success(message="Successfully logged out.")


# ── POST /api/auth/refresh ──────────────────────────────────


@auth_bp.route("/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    """
    Refresh an expired access token using a valid refresh token.

    Headers:
        Authorization: Bearer <refresh_token>

    Success response (200):
        {
            "success": true,
            "data": { "access_token": "eyJ..." }
        }
    """
    current_user_id = get_jwt_identity()
    new_access_token = create_access_token(identity=current_user_id)

    return api_success(data={"access_token": new_access_token})


# ── GET /api/auth/me ─────────────────────────────────────────


@auth_bp.route("/me", methods=["GET"])
@jwt_required()
def me():
    """
    Get the authenticated user's profile.

    Headers:
        Authorization: Bearer <access_token>

    Success response (200):
        {
            "success": true,
            "data": { "user": { ... } }
        }
    """
    current_user_id = get_jwt_identity()
    user = get_user_by_id(int(current_user_id))

    if not user:
        return api_error("Not Found", "User not found.", 404)

    if not user.is_active:
        return api_error("Account Disabled", "This account has been deactivated.", 403)

    return api_success(data={"user": user.to_dict()})


# ── Error handler local to this blueprint ────────────────────


@auth_bp.errorhandler(AuthServiceError)
def handle_auth_error(error):
    """Catch any AuthServiceError raised within this blueprint."""
    return api_error(error.__class__.__name__, error.message, error.status_code)
