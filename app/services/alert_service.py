"""
Alert service — orchestrates alert lifecycle.

Responsibilities:
    - Create alerts with risk scoring
    - Cache active alerts in Redis
    - Manage alert status transitions (with state machine validation)
    - Audit logging
"""

import json
import logging
from datetime import datetime, timezone

from app.extensions import db, get_redis
from app.models.alert import Alert, AlertLog
from app.models.risk import RiskScore
from app.services.risk_engine import compute_risk_score

logger = logging.getLogger("women_safety.services.alert")


# ── Exceptions ───────────────────────────────────────────────

class AlertServiceError(Exception):
    def __init__(self, message, status_code=400):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)


class AlertNotFoundError(AlertServiceError):
    def __init__(self, alert_id):
        super().__init__(f"Alert '{alert_id}' not found.", 404)


class InvalidTransitionError(AlertServiceError):
    """Raised when an alert status transition is not allowed."""
    def __init__(self, current_status, target_status):
        super().__init__(
            f"Cannot transition from '{current_status}' to '{target_status}'.",
            409,
        )


# ── State Machine ────────────────────────────────────────────
# Valid transitions: {current_status: [allowed_next_statuses]}

VALID_TRANSITIONS = {
    "triggered":    ["acknowledged", "responding", "resolved", "false_alarm"],
    "acknowledged": ["responding", "resolved", "false_alarm"],
    "responding":   ["resolved", "false_alarm"],
    "resolved":     [],       # terminal state
    "false_alarm":  [],       # terminal state
}


def _validate_transition(current_status: str, target_status: str) -> None:
    """Raise InvalidTransitionError if the transition is not allowed."""
    allowed = VALID_TRANSITIONS.get(current_status, [])
    if target_status not in allowed:
        raise InvalidTransitionError(current_status, target_status)


# ── Alert CRUD ───────────────────────────────────────────────

def create_alert(
    user_id: int,
    latitude: float,
    longitude: float,
    description: str | None = None,
    alert_type: str = "sos",
    location_accuracy: float | None = None,
) -> Alert:
    """
    Create a new alert, compute its risk score, and cache in Redis.

    Steps:
        1. Create Alert record (status=triggered)
        2. Compute risk score via the scoring engine
        3. Link risk score and set severity on the alert
        4. Write audit log entry
        5. Commit transaction
        6. Cache active alert in Redis (best-effort)
        7. Dispatch async processing

    Returns:
        The fully populated Alert instance.
    """
    now = datetime.now(timezone.utc)

    # 1. Create the alert
    alert = Alert(
        user_id=user_id,
        latitude=latitude,
        longitude=longitude,
        location_accuracy=location_accuracy,
        description=description,
        alert_type=alert_type,
        status="triggered",
        severity="medium",  # placeholder, updated by risk engine
        triggered_at=now,
    )
    db.session.add(alert)
    db.session.flush()  # get alert.id

    # 2. Compute risk score
    risk_score = compute_risk_score(
        user_id=user_id,
        latitude=latitude,
        longitude=longitude,
        alert_time=now,
    )

    # 3. Link risk score to alert
    alert.risk_score_id = risk_score.id
    alert.severity = risk_score.severity

    # 4. Audit log
    log_entry = AlertLog(
        alert_id=alert.id,
        action="triggered",
        actor="system",
        details=json.dumps({
            "risk_score": risk_score.score,
            "severity": risk_score.severity,
            "lat": latitude,
            "lng": longitude,
        }),
    )
    db.session.add(log_entry)

    # 5. Commit everything
    db.session.commit()

    # 6. Cache in Redis (best-effort, don't fail the alert if Redis is down)
    _cache_active_alert(alert)

    # 7. Dispatch async processing (notifications, escalation, pub/sub)
    _dispatch_async_processing(alert.id)

    logger.info(
        "Alert created: alert_id=%s user_id=%d severity=%s score=%d",
        alert.alert_id, user_id, alert.severity, risk_score.score,
    )

    return alert


def get_alert_by_id(alert_id: str) -> Alert | None:
    """Retrieve an alert by its public alert_id."""
    return Alert.query.filter_by(alert_id=alert_id).first()


def get_alerts_by_user(user_id: int, status: str | None = None, limit: int = 50) -> list[Alert]:
    """Retrieve alerts for a user, optionally filtered by status."""
    query = Alert.query.filter_by(user_id=user_id)
    if status:
        query = query.filter_by(status=status)
    return query.order_by(Alert.triggered_at.desc()).limit(limit).all()


def get_active_alerts(limit: int = 100) -> list[Alert]:
    """Retrieve all active (non-resolved) alerts."""
    return Alert.query.filter(
        Alert.status.in_(("triggered", "acknowledged", "responding"))
    ).order_by(Alert.triggered_at.desc()).limit(limit).all()


def acknowledge_alert(alert_id: str, actor: str = "system") -> Alert:
    """Transition alert from triggered to acknowledged."""
    alert = get_alert_by_id(alert_id)
    if not alert:
        raise AlertNotFoundError(alert_id)

    # State machine validation (finding 10.2)
    _validate_transition(alert.status, "acknowledged")

    alert.status = "acknowledged"
    alert.acknowledged_at = datetime.now(timezone.utc)

    db.session.add(AlertLog(
        alert_id=alert.id, action="acknowledged", actor=actor,
    ))
    db.session.commit()
    _cache_active_alert(alert)

    logger.info("Alert acknowledged: %s by %s", alert_id, actor)
    return alert


def resolve_alert(alert_id: str, actor: str = "system", is_false_alarm: bool = False) -> Alert:
    """Resolve or dismiss an alert."""
    alert = get_alert_by_id(alert_id)
    if not alert:
        raise AlertNotFoundError(alert_id)

    target_status = "false_alarm" if is_false_alarm else "resolved"

    # State machine validation (finding 10.2)
    _validate_transition(alert.status, target_status)

    alert.status = target_status
    alert.resolved_at = datetime.now(timezone.utc)

    db.session.add(AlertLog(
        alert_id=alert.id, action=alert.status, actor=actor,
    ))
    db.session.commit()
    _remove_cached_alert(alert)

    logger.info("Alert resolved: %s status=%s", alert_id, alert.status)
    return alert


# ── Redis Cache Layer ────────────────────────────────────────
#
# Key structure:
#   active_alert:{alert_id}  -> JSON hash    (TTL: 24 hours)
#   user_active_alerts:{uid} -> Set of alert_ids (TTL: 24 hours)
#   active_alerts_list       -> Sorted set (score=timestamp, TTL: 24 hours)
#
# Falls back gracefully if Redis is unavailable.

_CACHE_TTL = 86400  # 24 hours


def _cache_active_alert(alert: Alert):
    """Store an active alert in Redis for fast retrieval."""
    r = get_redis()
    if not r:
        return

    try:
        key = f"active_alert:{alert.alert_id}"
        user_key = f"user_active_alerts:{alert.user_id}"
        data = json.dumps(alert.to_redis_dict())

        pipe = r.pipeline()
        pipe.setex(key, _CACHE_TTL, data)
        pipe.sadd(user_key, alert.alert_id)
        pipe.expire(user_key, _CACHE_TTL)  # TTL on the set too (finding 6.1)
        pipe.zadd("active_alerts_list", {alert.alert_id: alert.triggered_at.timestamp()})
        pipe.expire("active_alerts_list", _CACHE_TTL)  # TTL on sorted set (finding 6.1)
        pipe.execute()

        logger.debug("Cached alert %s in Redis", alert.alert_id)
    except Exception as e:
        logger.warning("Redis cache write failed for %s: %s", alert.alert_id, e)


def _remove_cached_alert(alert: Alert):
    """Remove a resolved alert from Redis cache."""
    r = get_redis()
    if not r:
        return

    try:
        pipe = r.pipeline()
        pipe.delete(f"active_alert:{alert.alert_id}")
        pipe.srem(f"user_active_alerts:{alert.user_id}", alert.alert_id)
        pipe.zrem("active_alerts_list", alert.alert_id)
        pipe.execute()

        logger.debug("Removed alert %s from Redis", alert.alert_id)
    except Exception as e:
        logger.warning("Redis cache remove failed for %s: %s", alert.alert_id, e)


def get_cached_active_alerts(limit: int = 100) -> list[dict]:
    """Retrieve active alerts from Redis (fast path for dashboard)."""
    r = get_redis()
    if not r:
        return []

    try:
        alert_ids = r.zrevrange("active_alerts_list", 0, limit - 1)
        if not alert_ids:
            return []

        pipe = r.pipeline()
        for aid in alert_ids:
            aid_str = aid if isinstance(aid, str) else aid.decode()
            pipe.get(f"active_alert:{aid_str}")
        results = pipe.execute()

        # Use 'item' to avoid shadowing 'r' (finding 6.3)
        return [json.loads(item) for item in results if item]
    except Exception as e:
        logger.warning("Redis read failed: %s", e)
        return []


def _dispatch_async_processing(alert_id: int):
    """
    Dispatch the Celery task for async alert processing (best-effort).

    Skips dispatch if:
        - Flask is in TESTING mode
        - Celery is not installed
        - Broker is unreachable (non-blocking fail)
    """
    try:
        from flask import current_app
        if current_app.config.get("TESTING"):
            return  # Don't dispatch in test environment
    except RuntimeError:
        pass  # No app context (shouldn't happen, but safe)

    try:
        from app.tasks.alert_tasks import process_alert_async
        process_alert_async.delay(alert_id=alert_id)
        logger.debug("Dispatched async processing for alert id=%d", alert_id)
    except ImportError:
        logger.debug("Celery tasks not available - skipping async processing")
    except Exception as e:
        logger.warning("Failed to dispatch async task for alert id=%d: %s", alert_id, e)
