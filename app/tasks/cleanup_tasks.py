"""
Cleanup Celery tasks.

Periodic tasks for housekeeping:
    - Purge old location pings
    - Clean up resolved alerts' cache entries
    - Remove stale session data
"""

import logging
import os
from datetime import datetime, timedelta, timezone

from celery import shared_task
from celery.utils.log import get_task_logger

logger = get_task_logger(__name__)

# Configurable retention periods (days)
LOCATION_PING_RETENTION_DAYS = int(os.getenv("LOCATION_PING_RETENTION_DAYS", "30"))
RESOLVED_ALERT_LOG_RETENTION_DAYS = int(os.getenv("RESOLVED_ALERT_LOG_RETENTION_DAYS", "90"))


@shared_task(
    name="app.tasks.cleanup_tasks.cleanup_stale_data",
    acks_late=True,
)
def cleanup_stale_data():
    """
    Purge old data to keep the database lean.

    Removes:
        - Location pings older than 30 days (configurable)
        - Alert logs for resolved alerts older than 90 days (configurable)
    """
    from app.extensions import db
    from app.models.alert import Alert, AlertLog
    from app.models.location import LocationPing

    now = datetime.now(timezone.utc)
    results = {}

    # ── 1. Purge old location pings ──────────────────────────
    ping_cutoff = now - timedelta(days=LOCATION_PING_RETENTION_DAYS)
    deleted_pings = LocationPing.query.filter(
        LocationPing.timestamp < ping_cutoff
    ).delete(synchronize_session=False)
    results["deleted_location_pings"] = deleted_pings

    # ── 2. Purge old alert logs for resolved alerts ──────────
    log_cutoff = now - timedelta(days=RESOLVED_ALERT_LOG_RETENTION_DAYS)
    resolved_alert_ids = [a.id for a in Alert.query.filter(
        Alert.status.in_(("resolved", "false_alarm")),
        Alert.resolved_at < log_cutoff,
    ).with_entities(Alert.id).all()]

    deleted_logs = 0
    if resolved_alert_ids:
        deleted_logs = AlertLog.query.filter(
            AlertLog.alert_id.in_(resolved_alert_ids),
        ).delete(synchronize_session=False)
    results["deleted_alert_logs"] = deleted_logs

    db.session.commit()

    logger.info(
        "Cleanup complete: pings=%d, logs=%d",
        deleted_pings, deleted_logs,
    )
    return results


@shared_task(
    name="app.tasks.cleanup_tasks.cleanup_expired_cache",
    acks_late=True,
)
def cleanup_expired_cache():
    """
    Remove resolved/false_alarm alerts from Redis cache.

    Redis keys have TTLs, but this task ensures consistency
    by actively cleaning up alerts that have been resolved
    in the database but may still linger in cache.

    Optimised: uses a single batch query instead of N+1 (finding 5.1).
    """
    from app.extensions import db, get_redis
    from app.models.alert import Alert

    r = get_redis()
    if r is None:
        logger.debug("Redis not available, skipping cache cleanup")
        return {"cleaned": 0}

    try:
        # Get all alert IDs from the sorted set
        cached_ids = r.zrange("active_alerts_list", 0, -1)
        if not cached_ids:
            return {"cleaned": 0}

        # Normalise to strings
        cached_id_strs = [
            aid if isinstance(aid, str) else aid.decode()
            for aid in cached_ids
        ]

        # ── Batch query: fetch all matching alerts in one query (finding 5.1) ──
        alerts_map = {}
        if cached_id_strs:
            alerts = Alert.query.filter(
                Alert.alert_id.in_(cached_id_strs)
            ).all()
            alerts_map = {a.alert_id: a for a in alerts}

        cleaned = 0
        pipe = r.pipeline()

        for aid_str in cached_id_strs:
            alert = alerts_map.get(aid_str)
            # Remove if alert doesn't exist in DB or is no longer active
            if not alert or not alert.is_active:
                pipe.delete(f"active_alert:{aid_str}")
                pipe.zrem("active_alerts_list", aid_str)
                if alert:
                    pipe.srem(f"user_active_alerts:{alert.user_id}", aid_str)
                cleaned += 1

        if cleaned > 0:
            pipe.execute()

        logger.info("Cache cleanup: removed %d stale entries", cleaned)
        return {"cleaned": cleaned}

    except Exception as e:
        logger.warning("Cache cleanup failed: %s", e)
        return {"cleaned": 0, "error": str(e)}
