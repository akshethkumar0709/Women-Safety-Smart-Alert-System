"""
Flask application factory.

Creates and configures the Flask app with all extensions,
blueprints, error handlers, and JWT callbacks.
"""

import os

from dotenv import load_dotenv
from flask import Flask, jsonify

from config.logging_config import setup_logging
from config.settings import get_config


def create_app(config_override=None):
    """
    Application factory pattern.

    Args:
        config_override: Optional config class or dict to override defaults.

    Returns:
        Configured Flask application instance.
    """
    # Load .env file before reading any config
    load_dotenv()

    app = Flask(
        __name__,
        instance_relative_config=True,
    )

    # ── Configuration ────────────────────────────────────────
    app.config.from_object(get_config())
    if config_override:
        if isinstance(config_override, dict):
            app.config.update(config_override)
        else:
            app.config.from_object(config_override)

    # Ensure the instance folder exists (for SQLite DB)
    os.makedirs(app.instance_path, exist_ok=True)

    # ── Logging ──────────────────────────────────────────────
    logger = setup_logging("women_safety")
    app.logger.handlers = logger.handlers
    app.logger.setLevel(logger.level)

    # ── Extensions ───────────────────────────────────────────
    _register_extensions(app)

    # ── Blueprints ───────────────────────────────────────────
    _register_blueprints(app)

    # ── Error handlers ───────────────────────────────────────
    _register_error_handlers(app)

    # ── JWT callbacks ────────────────────────────────────────
    _register_jwt_callbacks(app)

    # ── Security middleware ───────────────────────────────────
    from app.middleware.security import register_security_middleware
    register_security_middleware(app)

    # ── Health check ─────────────────────────────────────────
    _register_health_check(app)

    # ── Celery ───────────────────────────────────────────────
    _init_celery(app)

    app.logger.info("Application created successfully [env=%s]", app.config.get("ENV", "development"))
    return app


def _register_extensions(app):
    """Initialise all Flask extensions with the app instance."""
    from app.extensions import bcrypt, cors, db, init_redis, jwt, limiter, migrate

    db.init_app(app)
    migrate.init_app(app, db)
    bcrypt.init_app(app)
    jwt.init_app(app)

    # CORS — restricted origins from config (finding 8.3)
    allowed_origins = app.config.get("ALLOWED_ORIGINS", ["http://localhost:5000"])
    cors.init_app(app, resources={r"/api/*": {"origins": allowed_origins}})

    # Configure limiter storage from app config
    limiter._storage_uri = app.config.get("RATELIMIT_STORAGE_URI", "memory://")
    limiter.init_app(app)

    # Redis (optional — graceful fallback)
    init_redis(app)


def _register_blueprints(app):
    """Register all Flask blueprints."""
    from app.blueprints.auth import auth_bp
    from app.blueprints.alert import alert_bp
    from app.blueprints.views import views_bp
    from app.blueprints.session import session_bp

    # API blueprints
    app.register_blueprint(auth_bp, url_prefix="/api/auth")
    app.register_blueprint(alert_bp, url_prefix="/api/alert")
    app.register_blueprint(session_bp, url_prefix="/api/session")

    # HTML page blueprint (no prefix — serves /, /login, /dashboard, etc.)
    app.register_blueprint(views_bp)


def _register_error_handlers(app):
    """Register global HTTP error handlers that return JSON."""
    from app.utils.responses import api_error

    @app.errorhandler(400)
    def bad_request(error):
        return api_error("Bad Request", str(error.description), 400)

    @app.errorhandler(401)
    def unauthorized(error):
        return api_error("Unauthorized", "Authentication is required to access this resource.", 401)

    @app.errorhandler(403)
    def forbidden(error):
        return api_error("Forbidden", "You do not have permission to access this resource.", 403)

    @app.errorhandler(404)
    def not_found(error):
        return api_error("Not Found", "The requested resource was not found.", 404)

    @app.errorhandler(405)
    def method_not_allowed(error):
        return api_error("Method Not Allowed", "The HTTP method is not allowed for this endpoint.", 405)

    @app.errorhandler(409)
    def conflict(error):
        return api_error("Conflict", str(error.description), 409)

    @app.errorhandler(422)
    def unprocessable(error):
        return api_error("Unprocessable Entity", str(error.description), 422)

    @app.errorhandler(429)
    def rate_limited(error):
        return api_error("Too Many Requests", "Rate limit exceeded. Please try again later.", 429)

    @app.errorhandler(500)
    def internal_error(error):
        app.logger.error("Internal server error: %s", error)
        return api_error(
            "Internal Server Error",
            "An unexpected error occurred. Please try again later.",
            500,
        )


def _register_jwt_callbacks(app):
    """Register custom JWT error response callbacks and blocklist check."""
    from app.extensions import is_token_blocklisted, jwt

    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return jsonify(
            success=False,
            error="Token Expired",
            message="The access token has expired. Please log in again.",
        ), 401

    @jwt.invalid_token_loader
    def invalid_token_callback(error_string):
        return jsonify(
            success=False,
            error="Invalid Token",
            message="The provided token is invalid.",
        ), 401

    @jwt.unauthorized_loader
    def missing_token_callback(error_string):
        return jsonify(
            success=False,
            error="Missing Token",
            message="An access token is required to access this resource.",
        ), 401

    @jwt.revoked_token_loader
    def revoked_token_callback(jwt_header, jwt_payload):
        return jsonify(
            success=False,
            error="Revoked Token",
            message="The token has been revoked.",
        ), 401

    # ── Blocklist check — called on every JWT-protected request ──
    @jwt.token_in_blocklist_loader
    def check_token_blocklist(jwt_header, jwt_payload):
        jti = jwt_payload.get("jti")
        return is_token_blocklisted(jti)


def _register_health_check(app):
    """Register health check endpoint with dependency probes."""

    @app.route("/health")
    def health_check():
        status = "healthy"
        checks = {"service": "women-safety-alert"}

        # DB probe
        try:
            from app.extensions import db
            db.session.execute(db.text("SELECT 1"))
            checks["database"] = "connected"
        except Exception:
            checks["database"] = "disconnected"
            status = "degraded"

        # Redis probe
        try:
            from app.extensions import get_redis
            r = get_redis()
            if r:
                r.ping()
                checks["redis"] = "connected"
            else:
                checks["redis"] = "not_configured"
        except Exception:
            checks["redis"] = "disconnected"
            status = "degraded"

        code = 200 if status == "healthy" else 503
        return jsonify(status=status, checks=checks), code


def _init_celery(app):
    """Initialize Celery with the Flask app context (best-effort)."""
    try:
        from app.celery_app import init_celery
        init_celery(app)
    except ImportError:
        app.logger.info("Celery not installed - background tasks disabled")
    except Exception as e:
        app.logger.warning("Celery init failed: %s - background tasks disabled", e)
