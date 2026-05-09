"""
Application configuration classes.

Follows 12-Factor App methodology:
  - All secrets loaded from environment variables
  - Sensible defaults for development
  - Separate classes for Dev / Test / Prod
"""

import os
from datetime import timedelta
from pathlib import Path

# Project root directory (one level above config/)
BASE_DIR = Path(__file__).resolve().parent.parent


class BaseConfig:
    """Shared configuration across all environments."""

    # --- Flask core ---
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-CHANGE-IN-PRODUCTION")
    JSON_SORT_KEYS = False

    # --- SQLAlchemy ---
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,  # detect stale connections
    }

    # --- JWT ---
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "jwt-dev-secret-CHANGE-IN-PRODUCTION")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES_MINUTES", "30"))
    )
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(
        days=int(os.getenv("JWT_REFRESH_TOKEN_EXPIRES_DAYS", "30"))
    )
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_ERROR_MESSAGE_KEY = "error"

    # --- Rate Limiting ---
    RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
    RATELIMIT_STRATEGY = "fixed-window"
    RATELIMIT_DEFAULT = "200/hour"

    # --- Bcrypt ---
    BCRYPT_LOG_ROUNDS = 12

    # --- CORS ---
    ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:5000").split(",")

    # --- Redis ---
    REDIS_URL = os.getenv("REDIS_URL", "")


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True

    @staticmethod
    def _default_db_uri():
        db_dir = BASE_DIR / "instance"
        db_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{db_dir / 'women_safety.db'}"

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL") or None
    # More verbose SQL logging in dev
    SQLALCHEMY_ECHO = False

    def __init__(self):
        if not self.SQLALCHEMY_DATABASE_URI:
            self.__class__.SQLALCHEMY_DATABASE_URI = self._default_db_uri()


class TestingConfig(BaseConfig):
    """Automated testing configuration."""

    TESTING = True
    DEBUG = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=5)
    BCRYPT_LOG_ROUNDS = 4  # faster hashing for tests
    RATELIMIT_ENABLED = False  # disable rate limiting in tests
    ALLOWED_ORIGINS = ["*"]  # permissive in tests
    REDIS_URL = ""  # no Redis in tests


class ProductionConfig(BaseConfig):
    """Production configuration — requires all env vars to be set."""

    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL", "")
    SECRET_KEY = os.getenv("SECRET_KEY", "")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")

    # Stricter rate limiting
    RATELIMIT_DEFAULT = "100/hour"

    # Connection pooling for PostgreSQL
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_size": 10,
        "max_overflow": 20,
        "pool_recycle": 300,
    }

    def __init__(self):
        """Validate that required env vars are set for production."""
        missing = []
        for var in ("DATABASE_URL", "SECRET_KEY", "JWT_SECRET_KEY"):
            if not os.getenv(var):
                missing.append(var)
        if missing:
            raise RuntimeError(
                f"Production requires these environment variables: {', '.join(missing)}"
            )


# Config registry — maps FLASK_ENV to config class
config_by_name = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config():
    """Return the config class matching the current FLASK_ENV."""
    env = os.getenv("FLASK_ENV", "development")
    config_cls = config_by_name.get(env, DevelopmentConfig)
    # Instantiate to trigger __init__ (e.g. DevelopmentConfig creates instance dir)
    instance = config_cls()
    return instance
