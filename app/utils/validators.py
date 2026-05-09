"""
Input validation utilities.

Centralised validation functions used by blueprints and services.
Returns (is_valid: bool, errors: list[str]) tuples.
"""

import re

# Pre-compiled patterns for performance
_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
)
_PHONE_REGEX = re.compile(
    r"^\+?[1-9]\d{6,14}$"  # E.164-ish: optional +, 7-15 digits
)
_NAME_REGEX = re.compile(
    r"^[a-zA-Z\s\-'.]{2,128}$"
)

# Password policy constants
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128


def validate_registration(data: dict) -> tuple[bool, list[str]]:
    """
    Validate user registration payload.

    Required fields: name, email, password
    Optional fields: phone

    Returns:
        Tuple of (is_valid, list_of_error_messages).
    """
    errors = []

    if not data:
        return False, ["Request body is required."]

    # --- Name ---
    name = data.get("name", "").strip()
    if not name:
        errors.append("Name is required.")
    elif not _NAME_REGEX.match(name):
        errors.append(
            "Name must be 2-128 characters and contain only letters, spaces, hyphens, or apostrophes."
        )

    # --- Email ---
    email = data.get("email", "").strip().lower()
    if not email:
        errors.append("Email is required.")
    elif not _EMAIL_REGEX.match(email):
        errors.append("A valid email address is required.")

    # --- Password ---
    password = data.get("password", "")
    if not password:
        errors.append("Password is required.")
    else:
        password_errors = _validate_password_strength(password)
        errors.extend(password_errors)

    # --- Phone (optional) ---
    phone = data.get("phone", "")
    if phone:
        cleaned_phone = phone.strip().replace(" ", "").replace("-", "")
        if not _PHONE_REGEX.match(cleaned_phone):
            errors.append("Phone number must be in international format (e.g. +919876543210).")

    return (len(errors) == 0, errors)


def validate_login(data: dict) -> tuple[bool, list[str]]:
    """
    Validate login payload.

    Required fields: email, password

    Returns:
        Tuple of (is_valid, list_of_error_messages).
    """
    errors = []

    if not data:
        return False, ["Request body is required."]

    email = data.get("email", "").strip()
    if not email:
        errors.append("Email is required.")

    password = data.get("password", "")
    if not password:
        errors.append("Password is required.")

    return (len(errors) == 0, errors)


def _validate_password_strength(password: str) -> list[str]:
    """
    Enforce password policy:
      - Min 8 characters
      - Max 128 characters
      - At least one uppercase letter
      - At least one lowercase letter
      - At least one digit
      - At least one special character
    """
    errors = []

    if len(password) < PASSWORD_MIN_LENGTH:
        errors.append(f"Password must be at least {PASSWORD_MIN_LENGTH} characters.")
    if len(password) > PASSWORD_MAX_LENGTH:
        errors.append(f"Password must be at most {PASSWORD_MAX_LENGTH} characters.")
    if not re.search(r"[A-Z]", password):
        errors.append("Password must contain at least one uppercase letter.")
    if not re.search(r"[a-z]", password):
        errors.append("Password must contain at least one lowercase letter.")
    if not re.search(r"\d", password):
        errors.append("Password must contain at least one digit.")
    if not re.search(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>\/?]", password):
        errors.append("Password must contain at least one special character.")

    return errors


def sanitize_string(value: str, max_length: int = 256) -> str:
    """Strip whitespace and truncate to max_length."""
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_length]


# ── Alert validation ─────────────────────────────────────────

VALID_ALERT_TYPES = ("sos", "geofence_breach", "risk_threshold", "manual")


def validate_alert(data: dict) -> tuple[bool, list[str]]:
    """
    Validate an alert trigger payload.

    Required: latitude, longitude
    Optional: description, alert_type, location_accuracy

    Returns:
        Tuple of (is_valid, list_of_error_messages).
    """
    errors = []

    if not data:
        return False, ["Request body is required."]

    # --- Latitude ---
    lat = data.get("latitude")
    if lat is None:
        errors.append("Latitude is required.")
    elif not isinstance(lat, (int, float)):
        errors.append("Latitude must be a number.")
    elif not (-90 <= lat <= 90):
        errors.append("Latitude must be between -90 and 90.")

    # --- Longitude ---
    lng = data.get("longitude")
    if lng is None:
        errors.append("Longitude is required.")
    elif not isinstance(lng, (int, float)):
        errors.append("Longitude must be a number.")
    elif not (-180 <= lng <= 180):
        errors.append("Longitude must be between -180 and 180.")

    # --- Alert type (optional) ---
    alert_type = data.get("alert_type")
    if alert_type and alert_type not in VALID_ALERT_TYPES:
        errors.append(f"alert_type must be one of: {', '.join(VALID_ALERT_TYPES)}.")

    # --- Description (optional, max 2000 chars) ---
    desc = data.get("description")
    if desc is not None:
        if not isinstance(desc, str):
            errors.append("Description must be a string.")
        elif len(desc) > 2000:
            errors.append("Description must be 2000 characters or fewer.")

    # --- Location accuracy (optional, positive float) ---
    acc = data.get("location_accuracy")
    if acc is not None:
        if not isinstance(acc, (int, float)) or acc < 0:
            errors.append("location_accuracy must be a positive number.")

    return (len(errors) == 0, errors)
