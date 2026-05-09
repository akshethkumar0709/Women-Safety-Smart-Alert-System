"""
Datetime utility helpers.

Shared timezone-aware datetime functions used across
the risk engine, Celery tasks, and services.
"""

from datetime import datetime, timezone


def ensure_aware(dt: datetime) -> datetime | None:
    """
    Ensure a datetime is timezone-aware.

    SQLite stores naive datetimes (no tzinfo).  This helper normalises
    them to UTC so that arithmetic works correctly against aware datetimes.

    Args:
        dt: A datetime that may or may not have tzinfo.

    Returns:
        The same datetime with tzinfo=UTC, or None if input was None.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
