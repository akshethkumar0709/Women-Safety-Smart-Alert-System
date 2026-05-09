"""
Celery configuration.

Defines broker, backend, serialisation, task routing,
retry policies, and Celery Beat schedule.

All intervals are configurable via environment variables.
"""

import os
from datetime import timedelta

# ── Broker & Backend (Redis DB 0 and DB 1) ───────────────────

broker_url = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/0")
result_backend = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/1")

# ── Serialisation ────────────────────────────────────────────

task_serializer = "json"
result_serializer = "json"
accept_content = ["json"]
timezone = "Asia/Kolkata"
enable_utc = True

# ── Task execution ───────────────────────────────────────────

task_track_started = True
task_acks_late = True           # re-deliver task if worker crashes mid-execution
worker_prefetch_multiplier = 1  # one task at a time per worker (fairness)
task_reject_on_worker_lost = True

# ── Result expiry ────────────────────────────────────────────

result_expires = 3600  # 1 hour

# ── Task routing (3 priority queues) ─────────────────────────
#   critical: SOS alerts, escalations
#   default:  risk recalculation, notifications
#   low:      cleanup, analytics

task_routes = {
    "app.tasks.alert_tasks.process_alert_async": {"queue": "critical"},
    "app.tasks.alert_tasks.notify_emergency_contacts": {"queue": "critical"},
    "app.tasks.alert_tasks.escalate_stale_alerts": {"queue": "critical"},
    "app.tasks.risk_tasks.recalculate_active_risk_scores": {"queue": "default"},
    "app.tasks.cleanup_tasks.cleanup_stale_data": {"queue": "low"},
    "app.tasks.cleanup_tasks.cleanup_expired_cache": {"queue": "low"},
}

# ── Retry policies ───────────────────────────────────────────

task_annotations = {
    "app.tasks.alert_tasks.notify_emergency_contacts": {
        "rate_limit": "30/m",
        "max_retries": 3,
        "default_retry_delay": 30,
    },
    "app.tasks.alert_tasks.process_alert_async": {
        "max_retries": 3,
        "default_retry_delay": 10,
    },
}

# ── Celery Beat schedule (periodic tasks) ────────────────────
#   All intervals are configurable via env vars (seconds).

ESCALATION_CHECK_INTERVAL = int(os.getenv("ESCALATION_CHECK_INTERVAL", "120"))  # 2 min
RISK_RECALC_INTERVAL = int(os.getenv("RISK_RECALC_INTERVAL", "300"))            # 5 min
CLEANUP_INTERVAL = int(os.getenv("CLEANUP_INTERVAL", "86400"))                  # 24 hours
CACHE_CLEANUP_INTERVAL = int(os.getenv("CACHE_CLEANUP_INTERVAL", "3600"))       # 1 hour

beat_schedule = {
    "escalate-stale-alerts": {
        "task": "app.tasks.alert_tasks.escalate_stale_alerts",
        "schedule": timedelta(seconds=ESCALATION_CHECK_INTERVAL),
        "options": {"queue": "critical"},
    },
    "recalculate-risk-scores": {
        "task": "app.tasks.risk_tasks.recalculate_active_risk_scores",
        "schedule": timedelta(seconds=RISK_RECALC_INTERVAL),
        "options": {"queue": "default"},
    },
    "cleanup-stale-data": {
        "task": "app.tasks.cleanup_tasks.cleanup_stale_data",
        "schedule": timedelta(seconds=CLEANUP_INTERVAL),
        "options": {"queue": "low"},
    },
    "cleanup-expired-cache": {
        "task": "app.tasks.cleanup_tasks.cleanup_expired_cache",
        "schedule": timedelta(seconds=CACHE_CLEANUP_INTERVAL),
        "options": {"queue": "low"},
    },
}
