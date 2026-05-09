"""
Alert, AlertLog, and AlertEscalation ORM models.

Implements the alert lifecycle from the architecture:
    triggered -> acknowledged -> responding -> resolved | false_alarm

Each alert carries:
    - A unique alert_id (UUID4) for public-facing references
    - GPS coordinates (latitude, longitude)
    - Severity derived from the risk scoring engine
    - Full audit trail via AlertLog
    - Escalation tracking via AlertEscalation
"""

import uuid
from datetime import datetime, timezone

from app.extensions import db


# ── Enumerations (stored as strings for SQLite compatibility) ──


ALERT_STATUSES = (
    "triggered",
    "acknowledged",
    "responding",
    "resolved",
    "false_alarm",
)

ALERT_SEVERITIES = (
    "low",
    "medium",
    "high",
    "critical",
)


def _generate_alert_id() -> str:
    """Generate a unique, URL-safe alert identifier."""
    return f"ALT-{uuid.uuid4().hex[:12].upper()}"


class Alert(db.Model):
    """
    Core alert entity — represents a single SOS / safety event.

    The alert_id field is the public-facing unique identifier
    (e.g. ALT-3F8A9B2C1D0E) used in APIs, notifications, and logs.
    The integer id is the internal primary key for joins.
    """

    __tablename__ = "alerts"

    # Composite indexes for common query patterns (finding 5.3)
    __table_args__ = (
        db.Index("ix_alerts_user_triggered", "user_id", "triggered_at"),
        db.Index("ix_alerts_status_triggered", "status", "triggered_at"),
    )

    # --- Primary key ---
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    # --- Public unique identifier ---
    alert_id = db.Column(
        db.String(20),
        unique=True,
        nullable=False,
        index=True,
        default=_generate_alert_id,
    )

    # --- Foreign keys ---
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    risk_score_id = db.Column(
        db.Integer,
        db.ForeignKey("risk_scores.id", ondelete="SET NULL"),
        nullable=True,
    )

    # --- Status & severity ---
    status = db.Column(
        db.String(20),
        nullable=False,
        default="triggered",
        server_default="triggered",
        index=True,
    )
    severity = db.Column(
        db.String(20),
        nullable=False,
        default="medium",
        server_default="medium",
    )

    # --- Geolocation ---
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    location_accuracy = db.Column(db.Float, nullable=True)  # meters

    # --- Context ---
    description = db.Column(db.Text, nullable=True)
    alert_type = db.Column(
        db.String(30),
        nullable=False,
        default="sos",
        server_default="sos",
    )  # sos | geofence_breach | risk_threshold | manual

    # --- Timestamps ---
    triggered_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True)
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # --- Relationships ---
    user = db.relationship("User", backref=db.backref("alerts", lazy="dynamic"))
    risk_score = db.relationship("RiskScore", backref="alert", uselist=False)
    logs = db.relationship(
        "AlertLog",
        backref="alert",
        lazy="dynamic",
        cascade="all, delete-orphan",
        order_by="AlertLog.timestamp.asc()",
    )
    escalations = db.relationship(
        "AlertEscalation",
        backref="alert",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    # ── Computed properties ──────────────────────────────────

    @property
    def is_active(self) -> bool:
        """An alert is active if it hasn't been resolved or dismissed."""
        return self.status in ("triggered", "acknowledged", "responding")

    @property
    def response_time_seconds(self) -> float | None:
        """Time from trigger to acknowledgement, in seconds."""
        if self.acknowledged_at and self.triggered_at:
            return (self.acknowledged_at - self.triggered_at).total_seconds()
        return None

    # ── Serialisation ────────────────────────────────────────

    def to_dict(self) -> dict:
        """Return a JSON-safe representation of the alert."""
        return {
            "id": self.id,
            "alert_id": self.alert_id,
            "user_id": self.user_id,
            "status": self.status,
            "severity": self.severity,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "location_accuracy": self.location_accuracy,
            "description": self.description,
            "alert_type": self.alert_type,
            "risk_score": self.risk_score.to_dict() if self.risk_score else None,
            "triggered_at": self.triggered_at.isoformat() if self.triggered_at else None,
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "resolved_at": self.resolved_at.isoformat() if self.resolved_at else None,
            "is_active": self.is_active,
            "response_time_seconds": self.response_time_seconds,
        }

    def to_redis_dict(self) -> dict:
        """Minimal representation for Redis active-alert cache."""
        return {
            "alert_id": self.alert_id,
            "user_id": self.user_id,
            "status": self.status,
            "severity": self.severity,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "alert_type": self.alert_type,
            "triggered_at": self.triggered_at.isoformat() if self.triggered_at else None,
        }

    def __repr__(self) -> str:
        return (
            f"<Alert alert_id={self.alert_id!r} user_id={self.user_id} "
            f"status={self.status!r} severity={self.severity!r}>"
        )


class AlertLog(db.Model):
    """
    Immutable audit log entry for an alert.

    Tracks every state transition and action taken on an alert.
    """

    __tablename__ = "alert_logs"

    __table_args__ = (
        db.Index("ix_alert_logs_alert_action", "alert_id", "action"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    alert_id = db.Column(
        db.Integer,
        db.ForeignKey("alerts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    action = db.Column(db.String(64), nullable=False)  # e.g. "triggered", "risk_scored", "escalated"
    actor = db.Column(db.String(128), nullable=False, default="system")  # user email or "system"
    details = db.Column(db.Text, nullable=True)  # JSON string for additional context

    timestamp = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "alert_id": self.alert_id,
            "action": self.action,
            "actor": self.actor,
            "details": self.details,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }

    def __repr__(self) -> str:
        return f"<AlertLog alert_id={self.alert_id} action={self.action!r}>"


class AlertEscalation(db.Model):
    """
    Escalation record — created when an alert's risk score
    exceeds the critical threshold and authorities are notified.
    """

    __tablename__ = "alert_escalations"

    # Composite index for escalation dedup check (finding 5.3)
    __table_args__ = (
        db.Index("ix_escalations_alert_level", "alert_id", "escalation_level"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    alert_id = db.Column(
        db.Integer,
        db.ForeignKey("alerts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    escalation_level = db.Column(db.Integer, nullable=False, default=1)
    notified_entity = db.Column(db.String(256), nullable=False)  # "police", "admin:user@email"
    method = db.Column(db.String(30), nullable=True)  # "sms", "email", "push", "api_call"

    escalated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "alert_id": self.alert_id,
            "escalation_level": self.escalation_level,
            "notified_entity": self.notified_entity,
            "method": self.method,
            "escalated_at": self.escalated_at.isoformat() if self.escalated_at else None,
        }

    def __repr__(self) -> str:
        return f"<AlertEscalation alert_id={self.alert_id} level={self.escalation_level}>"
