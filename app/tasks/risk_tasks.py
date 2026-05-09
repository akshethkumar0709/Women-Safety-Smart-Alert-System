"""
Risk recalculation Celery tasks.

Periodic task that re-scores all active alerts using the latest
location data. Runs every 5 minutes via Celery Beat.
"""

import logging
from datetime import datetime, timezone

from celery import shared_task
from celery.utils.log import get_task_logger

logger = get_task_logger(__name__)


@shared_task(
    name="app.tasks.risk_tasks.recalculate_active_risk_scores",
    acks_late=True,
)
def recalculate_active_risk_scores():
    """
    Recalculate risk scores for all active (non-resolved) alerts.

    This captures changes in:
        - New location pings received since last calculation
        - Time-of-day shifts (e.g. alert crossing into late-night hours)
        - New alerts from the same user (frequency factor)

    Uses compute_risk_preview() first to avoid creating orphan DB rows
    when the score hasn't changed meaningfully (finding 7.2).
    Only persists a new RiskScore if the delta >= 5 points.
    """
    from app.extensions import db
    from app.models.alert import Alert, AlertLog
    from app.services.risk_engine import compute_risk_preview, compute_risk_score

    now = datetime.now(timezone.utc)

    active_alerts = Alert.query.filter(
        Alert.status.in_(("triggered", "acknowledged", "responding"))
    ).all()

    if not active_alerts:
        logger.debug("No active alerts to recalculate")
        return {"recalculated": 0, "active": 0}

    updated = 0

    for alert in active_alerts:
        old_score = alert.risk_score.score if alert.risk_score else 0
        old_severity = alert.severity

        try:
            # Preview first — no DB write (finding 7.2)
            new_score, new_severity, _factors = compute_risk_preview(
                user_id=alert.user_id,
                latitude=alert.latitude,
                longitude=alert.longitude,
                alert_time=now,
            )

            # Only persist if the score changed meaningfully (>= 5 points)
            score_delta = abs(new_score - old_score)
            if score_delta < 5:
                continue  # No DB churn — just skip

            # Score changed enough — persist a new RiskScore
            new_risk = compute_risk_score(
                user_id=alert.user_id,
                latitude=alert.latitude,
                longitude=alert.longitude,
                alert_time=now,
            )

            # Update alert with new risk score
            alert.risk_score_id = new_risk.id
            alert.severity = new_risk.severity

            # Audit log for significant changes
            import json
            db.session.add(AlertLog(
                alert_id=alert.id,
                action="risk_recalculated",
                actor="celery:risk_recalc",
                details=json.dumps({
                    "old_score": old_score,
                    "new_score": new_risk.score,
                    "old_severity": old_severity,
                    "new_severity": new_risk.severity,
                    "delta": score_delta,
                }),
            ))

            updated += 1
            logger.info(
                "Risk recalculated: alert=%s score=%d->%d severity=%s->%s",
                alert.alert_id, old_score, new_risk.score,
                old_severity, new_risk.severity,
            )

        except Exception as exc:
            logger.error(
                "Failed to recalculate risk for alert %s: %s",
                alert.alert_id, exc,
            )
            continue

    db.session.commit()

    logger.info(
        "Risk recalculation complete: %d/%d alerts updated",
        updated, len(active_alerts),
    )
    return {"recalculated": updated, "active": len(active_alerts)}
