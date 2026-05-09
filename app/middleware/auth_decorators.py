"""
Authentication decorators for role-based access control.

Usage:
    @admin_required()
    def admin_only_view():
        ...

    @role_required("responder", "admin")
    def responder_view():
        ...
"""

import functools
import logging

from flask import jsonify
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from app.services import get_user_by_id

logger = logging.getLogger("women_safety.middleware.auth")


def admin_required():
    """
    Decorator that requires the current user to have the 'admin' role.
    Must be used on routes that already expect a JWT.
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            user_id = get_jwt_identity()
            user = get_user_by_id(int(user_id))

            if not user:
                return jsonify(
                    success=False,
                    error="Unauthorized",
                    message="User not found.",
                ), 401

            if not user.is_admin:
                logger.warning(
                    "Admin access denied for user_id=%s on %s",
                    user_id,
                    fn.__name__,
                )
                return jsonify(
                    success=False,
                    error="Forbidden",
                    message="Administrator privileges are required.",
                ), 403

            return fn(*args, **kwargs)
        return wrapper
    return decorator


def role_required(*allowed_roles: str):
    """
    Decorator that restricts access to users with one of the specified roles.

    Args:
        *allowed_roles: One or more role strings (e.g. "admin", "responder").
    """
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            user_id = get_jwt_identity()
            user = get_user_by_id(int(user_id))

            if not user:
                return jsonify(
                    success=False,
                    error="Unauthorized",
                    message="User not found.",
                ), 401

            if user.role not in allowed_roles:
                logger.warning(
                    "Role check failed: user_id=%s, role=%s, required=%s",
                    user_id,
                    user.role,
                    allowed_roles,
                )
                return jsonify(
                    success=False,
                    error="Forbidden",
                    message=f"One of the following roles is required: {', '.join(allowed_roles)}.",
                ), 403

            return fn(*args, **kwargs)
        return wrapper
    return decorator
