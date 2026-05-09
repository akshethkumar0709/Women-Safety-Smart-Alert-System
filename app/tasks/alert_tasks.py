"""
Alert-related Celery tasks.

Tasks:
    process_alert_async      — Async wrapper: risk score + notifications + Redis
    notify_emergency_contacts — Fan-out SMS/email to all contacts (with retries)
    escalate_stale_alerts    — Periodic: escalate triggered alerts older than threshold
"""

import json
import logging
import os
from datetime import datetime, timedelta, timezone

from celery import shared_task
from celery.utils.log import get_task_logger

logger = get_task_logger(__name__)

# Configurable thresholds (seconds)
ESCALATION_THRESHOLD = int(os.getenv("ESCALATION_THRESHOLD_SECONDS", "300"))  # 5 min
CRITICAL_SCORE_THRESHOLD = int(os.getenv("CRITICAL_SCORE_THRESHOLD", "80"))


# ══════════════════════════════════════════════════════════════
# Task 1: Process Alert Asynchronously
# ══════════════════════════════════════════════════════════════
# Called by the alert blueprint after creating the alert record.
# Performs the heavy lifting outside the HTTP request cycle:
#   - Dispatch notifications to emergency contacts
#   - Publish to Redis Pub/Sub for SSE
#   - Auto-escalate if critical
#
# IDEMPOTENCY: Uses a Redis key to prevent duplicate processing
# on retries (finding 7.1).

@shared_task(
    bind=True,
    name="app.tasks.alert_tasks.process_alert_async",
    max_retries=3,
    default_retry_delay=10,
    acks_late=True,
)
def process_alert_async(self, alert_id: int):
    """
    Process an alert asynchronously after creation.

    Args:
        alert_id: The internal integer ID of the alert.

    Retry: Up to 3 times with 10s base delay (exponential backoff).
    Idempotent: skips if already processed (Redis/DB check).
    """
    from app.extensions import db, get_redis
    from app.models.alert import Alert, AlertEscalation, AlertLog
    from app.models.user import User

    try:
        # ── Idempotency check (finding 7.1) ──────────────────
        idempotency_key = f"alert_processed:{alert_id}"
        r = get_redis()
        if r:
            if r.exists(idempotency_key):
                logger.info("Alert id=%d already processed (idempotency key exists), skipping", alert_id)
                return {"status": "skipped", "reason": "already_processed"}

        # Also check DB for processed log entry (fallback if Redis unavailable)
        already_processed = AlertLog.query.filter_by(
            alert_id=alert_id, action="processed"
        ).first()
        if already_processed:
            logger.info("Alert id=%d already processed (DB log exists), skipping", alert_id)
            return {"status": "skipped", "reason": "already_processed"}

        alert = db.session.get(Alert, alert_id)
        if not alert:
            logger.error("Alert id=%d not found, skipping", alert_id)
            return {"status": "error", "detail": "alert_not_found"}

        user = db.session.get(User, alert.user_id)
        if not user:
            logger.error("User id=%d not found for alert %s", alert.user_id, alert.alert_id)
            return {"status": "error", "detail": "user_not_found"}

        logger.info(
            "Processing alert %s (user=%d, severity=%s, score=%s)",
            alert.alert_id, alert.user_id, alert.severity,
            alert.risk_score.score if alert.risk_score else "N/A",
        )

        # ── 1. Dispatch notifications to emergency contacts ──
        contacts = user.emergency_contacts.all()
        if contacts:
            for contact in contacts:
                notify_emergency_contacts.delay(
                    alert_id=alert.id,
                    contact_name=contact.name,
                    contact_phone=contact.phone,
                    alert_data={
                        "alert_id": alert.alert_id,
                        "user_name": user.name,
                        "severity": alert.severity,
                        "latitude": alert.latitude,
                        "longitude": alert.longitude,
                        "description": alert.description or "SOS Alert",
                    },
                )
            logger.info("Queued notifications for %d contacts", len(contacts))

        # ── 2. Publish to Redis Pub/Sub for SSE ──────────────
        _publish_alert_event(alert)

        # ── 3. Auto-escalate if critical ─────────────────────
        risk_score = alert.risk_score.score if alert.risk_score else 0
        if risk_score >= CRITICAL_SCORE_THRESHOLD:
            escalation = AlertEscalation(
                alert_id=alert.id,
                escalation_level=1,
                notified_entity="authorities",
                method="auto_escalation",
            )
            db.session.add(escalation)
            db.session.add(AlertLog(
                alert_id=alert.id,
                action="auto_escalated",
                actor="celery:process_alert",
                details=json.dumps({
                    "risk_score": risk_score,
                    "threshold": CRITICAL_SCORE_THRESHOLD,
                    "reason": "Score exceeded critical threshold",
                }),
            ))
            db.session.commit()
            logger.warning(
                "CRITICAL: Alert %s auto-escalated (score=%d >= %d)",
                alert.alert_id, risk_score, CRITICAL_SCORE_THRESHOLD,
            )

        # ── 4. Log processing complete ───────────────────────
        db.session.add(AlertLog(
            alert_id=alert.id,
            action="processed",
            actor="celery:process_alert",
            details=json.dumps({"task_id": self.request.id}),
        ))
        db.session.commit()

        # ── 5. Set idempotency key in Redis (TTL=1 hour) ─────
        if r:
            try:
                r.setex(idempotency_key, 3600, "1")
            except Exception:
                pass  # Non-critical

        logger.info("Alert %s processing complete", alert.alert_id)
        return {
            "status": "processed",
            "alert_id": alert.alert_id,
            "severity": alert.severity,
            "contacts_notified": len(contacts),
        }

    except Exception as exc:
        logger.error(
            "Failed to process alert id=%d: %s (attempt %d/%d)",
            alert_id, exc, self.request.retries + 1, self.max_retries + 1,
        )
        raise self.retry(
            exc=exc,
            countdown=10 * (2 ** self.request.retries),  # exponential backoff: 10, 20, 40s
        )


# ══════════════════════════════════════════════════════════════
# Task 2: Notify Emergency Contacts
# ══════════════════════════════════════════════════════════════
# Fan-out task: one task per contact for independent retries.
# In production, this would call Twilio SMS + SendGrid email.

@shared_task(
    bind=True,
    name="app.tasks.alert_tasks.notify_emergency_contacts",
    max_retries=3,
    default_retry_delay=30,
    rate_limit="30/m",
    acks_late=True,
)
def notify_emergency_contacts(
    self,
    alert_id: int,
    contact_name: str,
    contact_phone: str,
    alert_data: dict,
):
    """
    Send notification to a single emergency contact.

    In production:
        - SMS via Twilio
        - Email via SendGrid
        - Push notification via FCM

    Retry: Up to 3 times with 30s base (exponential backoff: 30, 60, 120s).
    Rate limit: 30 notifications per minute.
    """
    try:
        # ── SMS notification (stub — replace with Twilio in production) ──
        logger.info(
            "NOTIFY [SMS] -> %s (%s): Alert %s from %s - %s severity at (%s, %s)",
            contact_name,
            contact_phone,
            alert_data.get("alert_id"),
            alert_data.get("user_name"),
            alert_data.get("severity"),
            alert_data.get("latitude"),
            alert_data.get("longitude"),
        )

        # ── In production, this would be:
        # from twilio.rest import Client
        # client = Client(TWILIO_SID, TWILIO_AUTH)
        # message = client.messages.create(
        #     body=f"EMERGENCY: {alert_data['user_name']} triggered SOS alert. "
        #          f"Location: https://maps.google.com/?q={alert_data['latitude']},{alert_data['longitude']}",
        #     from_=TWILIO_FROM,
        #     to=contact_phone,
        # )

        # Log successful notification
        from app.extensions import db
        from app.models.alert import AlertLog

        db.session.add(AlertLog(
            alert_id=alert_id,
            action="contact_notified",
            actor="celery:notify",
            details=json.dumps({
                "contact": contact_name,
                "phone": contact_phone,
                "method": "sms",
                "task_id": self.request.id,
            }),
        ))
        db.session.commit()

        return {
            "status": "notified",
            "contact": contact_name,
            "phone": contact_phone,
        }

    except Exception as exc:
        logger.error(
            "Failed to notify %s (%s): %s (attempt %d/%d)",
            contact_name, contact_phone, exc,
            self.request.retries + 1, self.max_retries + 1,
        )
        raise self.retry(
            exc=exc,
            countdown=30 * (2 ** self.request.retries),  # 30, 60, 120s
        )


# ══════════════════════════════════════════════════════════════
# Task 3: Escalate Stale Alerts (Periodic — Celery Beat)
# ══════════════════════════════════════════════════════════════
# Runs every 2 minutes. Finds triggered alerts that have not
# been acknowledged within the escalation threshold and bumps
# their escalation level.

@shared_task(
    name="app.tasks.alert_tasks.escalate_stale_alerts",
    acks_late=True,
)
def escalate_stale_alerts():
    """
    Find and escalate alerts that have been in 'triggered' state
    longer than ESCALATION_THRESHOLD_SECONDS without acknowledgement.

    Escalation levels:
        Level 1 (>5 min):  Notify admin
        Level 2 (>15 min): Notify authorities
        Level 3 (>30 min): Maximum escalation — repeated authority notification
    """
    from app.extensions import db
    from app.models.alert import Alert, AlertEscalation, AlertLog
    from app.utils.datetime_helpers import ensure_aware

    now = datetime.now(timezone.utc)
    threshold = now - timedelta(seconds=ESCALATION_THRESHOLD)

    stale_alerts = Alert.query.filter(
        Alert.status == "triggered",
        Alert.triggered_at <= threshold,
    ).all()

    if not stale_alerts:
        logger.debug("No stale alerts found")
        return {"escalated": 0}

    escalated_count = 0

    for alert in stale_alerts:
        triggered_at = ensure_aware(alert.triggered_at)
        age_minutes = (now - triggered_at).total_seconds() / 60

        # Determine escalation level based on age
        if age_minutes >= 30:
            level = 3
            entity = "authorities:max_escalation"
        elif age_minutes >= 15:
            level = 2
            entity = "authorities"
        else:
            level = 1
            entity = "admin"

        # Check if this level was already escalated
        existing = AlertEscalation.query.filter_by(
            alert_id=alert.id,
            escalation_level=level,
        ).first()

        if existing:
            continue  # Already escalated at this level

        # Create escalation record
        escalation = AlertEscalation(
            alert_id=alert.id,
            escalation_level=level,
            notified_entity=entity,
            method="auto_escalation",
        )
        db.session.add(escalation)

        # Update alert status
        alert.status = "responding" if level >= 2 else alert.status

        # Audit log
        db.session.add(AlertLog(
            alert_id=alert.id,
            action=f"escalated_level_{level}",
            actor="celery:escalation",
            details=json.dumps({
                "age_minutes": round(age_minutes, 1),
                "level": level,
                "entity": entity,
            }),
        ))

        escalated_count += 1
        logger.warning(
            "Escalated alert %s to level %d (age=%.1f min, entity=%s)",
            alert.alert_id, level, age_minutes, entity,
        )

    db.session.commit()

    logger.info("Escalation check complete: %d alert(s) escalated", escalated_count)
    return {"escalated": escalated_count, "checked": len(stale_alerts)}


# ── Helper: Publish alert event to Redis Pub/Sub ─────────────

def _publish_alert_event(alert):
    """Publish an alert event to Redis Pub/Sub for SSE consumers."""
    try:
        from app.extensions import get_redis
        r = get_redis()
        if r is None:
            return

        event_data = json.dumps({
            "type": "alert_update",
            "alert_id": alert.alert_id,
            "status": alert.status,
            "severity": alert.severity,
            "user_id": alert.user_id,
            "latitude": alert.latitude,
            "longitude": alert.longitude,
            "triggered_at": alert.triggered_at.isoformat() if alert.triggered_at else None,
        })
        r.publish("alerts", event_data)
        logger.debug("Published alert event for %s", alert.alert_id)
    except Exception as e:
        logger.warning("Redis pub/sub publish failed: %s", e)
