"""
Services package — re-exports for convenient imports.

Usage:
    from app.services import register_user, authenticate_user
    from app.services import AuthServiceError, DuplicateEmailError
"""

from app.services.auth_service import (  # noqa: F401
    AccountDisabledError,
    AuthServiceError,
    DuplicateEmailError,
    InvalidCredentialsError,
    authenticate_user,
    get_user_by_email,
    get_user_by_id,
    register_user,
)
