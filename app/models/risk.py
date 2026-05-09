"""
RiskScore ORM model.

Stores the output of the risk scoring engine for each alert,
including the overall score (0-100), the breakdown of individual
factor contributions, and the computed severity level.
"""

import json
from datetime import datetime, timezone

from app.extensions import db


class RiskScore(db.Model):
    """
    A computed risk score for a specific user/alert context.

    The `factors` field stores a JSON breakdown of how each
    scoring dimension contributed to the final score:
        {
            "time_of_day": {"score": 25, "weight": 0.25, "detail": "Late night (02:30)"},
            "alert_frequency": {"score": 18, "weight": 0.20, "detail": "3 alerts in 24h"},
            ...
        }
    """

    __tablename__ = "risk_scores"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # --- Score ---
    score = db.Column(db.Integer, nullable=False)  # 0-100
    severity = db.Column(
        db.String(20),
        nullable=False,
        default="medium",
    )  # low | medium | high | critical

    # --- Factor breakdown (stored as JSON text for SQLite compatibility) ---
    _factors = db.Column("factors", db.Text, nullable=True)

    # --- Metadata ---
    computed_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    # --- Relationships ---
    user = db.relationship("User", backref=db.backref("risk_scores", lazy="dynamic"))

    # ── Factors property (JSON <-> dict) ─────────────────────

    @property
    def factors(self) -> dict:
        """Deserialise the JSON factors string into a dict."""
        if self._factors:
            try:
                return json.loads(self._factors)
            except (json.JSONDecodeError, TypeError):
                return {}
        return {}

    @factors.setter
    def factors(self, value: dict) -> None:
        """Serialise a dict into a JSON string for storage."""
        self._factors = json.dumps(value, default=str) if value else None

    # ── Serialisation ────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "score": self.score,
            "severity": self.severity,
            "factors": self.factors,
            "computed_at": self.computed_at.isoformat() if self.computed_at else None,
        }

    def __repr__(self) -> str:
        return f"<RiskScore id={self.id} user_id={self.user_id} score={self.score} severity={self.severity!r}>"
