"""
Authentication service — business logic layer.

Contains all auth-related operations, completely decoupled
from HTTP/Flask so it can be reused by Celery tasks, CLI
commands, or tests.
"""

import logging
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.user import User

logger = logging.getLogger("women_safety.services.auth")


class AuthServiceError(Exception):
    """Base exception for auth service errors."""

    def __init__(self, message: str, status_code: int = 400):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class DuplicateEmailError(AuthServiceError):
    """Raised when a user tries to register with an existing email."""

    def __init__(self, email: str):
        super().__init__(
            message=f"An account with email '{email}' already exists.",
            status_code=409,
        )


class InvalidCredentialsError(AuthServiceError):
    """Raised on failed login — deliberately vague to prevent enumeration."""

    def __init__(self):
        super().__init__(
            message="Invalid email or password.",
            status_code=401,
        )


class AccountDisabledError(AuthServiceError):
    """Raised when a disabled account attempts to log in."""

    def __init__(self):
        super().__init__(
            message="This account has been deactivated. Contact an administrator.",
            status_code=403,
        )


def register_user(
    name: str,
    email: str,
    password: str,
    phone: str | None = None,
    role: str = "user",
) -> User:
    """
    Create a new user account.

    Args:
        name: Full name.
        email: Unique email address (will be lowercased).
        password: Plain-text password (will be hashed).
        phone: Optional phone number.
        role: User role — 'user' (default), 'admin', or 'responder'.

    Returns:
        The newly created User instance.

    Raises:
        DuplicateEmailError: If the email is already registered.
    """
    email = email.strip().lower()

    # Check for existing user first (avoids relying solely on DB constraint)
    existing = User.query.filter_by(email=email).first()
    if existing:
        logger.warning("Registration failed — duplicate email: %s", email)
        raise DuplicateEmailError(email)

    user = User(
        name=name.strip(),
        email=email,
        phone=phone.strip() if phone else None,
        role=role,
        is_active=True,
        password_hash="",  # placeholder, set below
    )
    user.set_password(password)

    try:
        db.session.add(user)
        db.session.commit()
        logger.info("User registered: id=%d, email=%s, role=%s", user.id, user.email, user.role)
        return user
    except IntegrityError:
        db.session.rollback()
        logger.warning("Registration IntegrityError for email: %s", email)
        raise DuplicateEmailError(email)


def authenticate_user(email: str, password: str) -> User:
    """
    Authenticate a user by email + password.

    Args:
        email: The user's email address.
        password: Plain-text password to verify.

    Returns:
        The authenticated User instance.

    Raises:
        InvalidCredentialsError: If email not found or password doesn't match.
        AccountDisabledError: If the user's account is deactivated.
    """
    email = email.strip().lower()

    user = User.query.filter_by(email=email).first()
    if not user:
        logger.warning("Login failed — email not found: %s", email)
        raise InvalidCredentialsError()

    if not user.check_password(password):
        logger.warning("Login failed — wrong password for user id=%d", user.id)
        raise InvalidCredentialsError()

    if not user.is_active:
        logger.warning("Login failed — account disabled for user id=%d", user.id)
        raise AccountDisabledError()

    # Update last-activity timestamp
    user.updated_at = datetime.now(timezone.utc)
    db.session.commit()

    logger.info("User authenticated: id=%d, email=%s", user.id, user.email)
    return user


def get_user_by_id(user_id: int) -> User | None:
    """Retrieve a user by primary key. Returns None if not found."""
    return db.session.get(User, user_id)


def get_user_by_email(email: str) -> User | None:
    """Retrieve a user by email address."""
    return User.query.filter_by(email=email.strip().lower()).first()
