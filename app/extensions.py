"""
Flask extension instances.

Extensions are instantiated here (without an app) and then
initialised inside create_app() via init_app(). This avoids
circular imports when models or blueprints need to reference
db, bcrypt, jwt, etc.
"""

import logging
import os

from flask_bcrypt import Bcrypt
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

logger = logging.getLogger("women_safety.extensions")

# --- Database ORM ---
db = SQLAlchemy()

# --- Schema migrations ---
migrate = Migrate()

# --- Password hashing ---
bcrypt = Bcrypt()

# --- JWT authentication ---
jwt = JWTManager()

# --- Cross-Origin Resource Sharing ---
cors = CORS()

# --- Rate limiting ---
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["200 per hour"],
    storage_uri="memory://",
)

# --- Redis (optional — graceful fallback if unavailable) ---
_redis_url = None  # stored for lazy re-init after fork


def _create_redis_client(redis_url: str):
    """
    Create a new Redis client from URL.

    Separated from init_redis() so it can be called again
    after a Gunicorn fork (fork-safe pattern).
    """
    try:
        import redis
        client = redis.from_url(redis_url, decode_responses=True)
        client.ping()
        return client
    except ImportError:
        logger.warning("redis package not installed - Redis features disabled")
        return None
    except Exception as e:
        logger.warning("Redis connection failed (%s) - features disabled", e)
        return None


# Lazy-initialized Redis client (per-process safe)
redis_client = None


def init_redis(app):
    """
    Initialise the Redis client from app config.

    The actual client creation is deferred to get_redis() for
    fork-safety. Here we only store the URL.
    """
    global _redis_url, redis_client
    redis_url = app.config.get("REDIS_URL") or os.getenv("REDIS_URL")

    if not redis_url:
        logger.info("REDIS_URL not configured - Redis features disabled")
        return

    _redis_url = redis_url
    redis_client = _create_redis_client(redis_url)
    if redis_client:
        logger.info("Redis connected: %s", redis_url)


def get_redis():
    """
    Get the Redis client, re-creating if needed (fork-safe).

    Returns None if Redis is not configured or unavailable.
    This replaces the old pattern of pinging on every call.
    """
    global redis_client
    if redis_client is not None:
        return redis_client
    if _redis_url:
        redis_client = _create_redis_client(_redis_url)
    return redis_client


# ── JWT Token Blocklist ──────────────────────────────────────
# Stores revoked JWT jti values in Redis with TTL matching
# the token's remaining lifetime. Falls back to in-memory
# set if Redis is unavailable.

_token_blocklist_memory: set[str] = set()


def add_token_to_blocklist(jti: str, ttl_seconds: int = 1800):
    """Add a JWT token ID to the blocklist (for logout)."""
    r = get_redis()
    if r:
        try:
            r.setex(f"jwt_blocklist:{jti}", ttl_seconds, "1")
            return
        except Exception as e:
            logger.warning("Redis blocklist write failed: %s", e)
    # Fallback to in-memory (not distributed, but functional)
    _token_blocklist_memory.add(jti)


def is_token_blocklisted(jti: str) -> bool:
    """Check if a JWT token ID has been revoked."""
    r = get_redis()
    if r:
        try:
            return r.exists(f"jwt_blocklist:{jti}") > 0
        except Exception as e:
            logger.warning("Redis blocklist read failed: %s", e)
    return jti in _token_blocklist_memory
