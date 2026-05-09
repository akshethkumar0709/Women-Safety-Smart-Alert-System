"""
User and EmergencyContact ORM models.

Follows the architecture's data model specification:
  - User: id, name, email (unique), phone, password_hash, role, is_active, created_at, updated_at
  - EmergencyContact: id, user_id (FK), name, phone, relationship, priority
"""

from datetime import datetime, timezone

from app.extensions import bcrypt, db


class User(db.Model):
    """Application user — can be a regular user, responder, or admin."""

    __tablename__ = "users"

    # --- Primary key ---
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)

    # --- Profile ---
    name = db.Column(db.String(128), nullable=False)
    email = db.Column(db.String(256), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20), nullable=True)
    password_hash = db.Column(db.String(256), nullable=False)

    # --- Role & status ---
    role = db.Column(
        db.String(20),
        nullable=False,
        default="user",
        server_default="user",
    )  # user | admin | responder
    is_active = db.Column(db.Boolean, nullable=False, default=True, server_default="1")

    # --- Timestamps ---
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    # --- Relationships ---
    emergency_contacts = db.relationship(
        "EmergencyContact",
        backref="user",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    # ── Password management ──────────────────────────────────

    def set_password(self, plain_password: str) -> None:
        """Hash and store the password using bcrypt."""
        self.password_hash = bcrypt.generate_password_hash(plain_password).decode("utf-8")

    def check_password(self, plain_password: str) -> bool:
        """Verify a plain-text password against the stored hash."""
        return bcrypt.check_password_hash(self.password_hash, plain_password)

    # ── Role checks ──────────────────────────────────────────

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_responder(self) -> bool:
        return self.role == "responder"

    # ── Serialisation ────────────────────────────────────────

    def to_dict(self) -> dict:
        """Return a JSON-safe representation (excludes password_hash)."""
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "phone": self.phone,
            "role": self.role,
            "is_active": self.is_active,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r} role={self.role!r}>"


class EmergencyContact(db.Model):
    """
    Emergency contact linked to a user.

    Priority 1 = primary contact (notified first during SOS).
    """

    __tablename__ = "emergency_contacts"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(128), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    relationship = db.Column(db.String(64), nullable=False)  # e.g. parent, friend, spouse
    priority = db.Column(db.Integer, nullable=False, default=1)  # 1 = highest

    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "phone": self.phone,
            "relationship": self.relationship,
            "priority": self.priority,
        }

    def __repr__(self) -> str:
        return f"<EmergencyContact id={self.id} user_id={self.user_id} name={self.name!r}>"
