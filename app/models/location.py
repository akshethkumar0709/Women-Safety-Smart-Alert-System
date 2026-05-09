"""
Location-related ORM models.

LocationPing: continuous GPS pings from the user's device.
    Used by the risk scoring engine to detect speed anomalies
    and movement patterns.
"""

from datetime import datetime, timezone

from app.extensions import db


class LocationPing(db.Model):
    """
    A single GPS coordinate received from a user's device.

    Stored in chronological order and used for:
      - Risk scoring (speed anomalies, stationary detection)
      - Alert context (last known positions)
      - Geofence breach detection (future phase)
    """

    __tablename__ = "location_pings"

    # Composite index for risk engine queries (finding 5.3)
    __table_args__ = (
        db.Index("ix_location_pings_user_ts", "user_id", "timestamp"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    accuracy = db.Column(db.Float, nullable=True)  # GPS accuracy in meters
    speed = db.Column(db.Float, nullable=True)  # m/s from device, can be None
    altitude = db.Column(db.Float, nullable=True)  # meters above sea level
    heading = db.Column(db.Float, nullable=True)  # compass bearing 0-360

    timestamp = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    # --- Relationships ---
    user = db.relationship("User", backref=db.backref("location_pings", lazy="dynamic"))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "accuracy": self.accuracy,
            "speed": self.speed,
            "altitude": self.altitude,
            "heading": self.heading,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }

    def __repr__(self) -> str:
        return (
            f"<LocationPing id={self.id} user_id={self.user_id} "
            f"lat={self.latitude:.4f} lng={self.longitude:.4f}>"
        )
