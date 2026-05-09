"""
Security middleware — production hardening.

Adds:
    - Security response headers (XSS, HSTS, CSP, etc.)
    - Request ID tracking for log correlation
    - Request timing and logging (merged from request_logger.py)
"""

import logging
import time
import uuid

from flask import g, request

logger = logging.getLogger("women_safety.middleware.security")


def register_security_middleware(app):
    """Register all security middleware with the Flask app."""

    # ── Request start timer + Request ID ─────────────────────
    @app.before_request
    def before_request_setup():
        """Assign a unique request ID and start the response timer."""
        g.request_id = request.headers.get("X-Request-ID", str(uuid.uuid4())[:8])
        g.request_start_time = time.perf_counter()

    # ── Security Headers ─────────────────────────────────────
    @app.after_request
    def set_security_headers(response):
        """Add production security headers to every response."""
        # Prevent XSS (browser will stop rendering if XSS detected)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Content Security Policy (strict for templates)
        if "text/html" in response.content_type:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com https://unpkg.com; "
                "font-src 'self' https://fonts.gstatic.com https://cdn.jsdelivr.net; "
                "img-src 'self' data: https://*.tile.openstreetmap.org; "
                "connect-src 'self'; "
                "frame-ancestors 'none'; "
            )

        # HSTS (production only)
        if not app.debug:
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains; preload"
            )

        # Request ID for tracing
        response.headers["X-Request-ID"] = getattr(g, "request_id", "unknown")

        # Response timing header (merged from request_logger.py)
        start = g.get("request_start_time")
        if start:
            duration_ms = (time.perf_counter() - start) * 1000
            response.headers["X-Response-Time"] = f"{duration_ms:.1f}ms"

        return response

    # ── Request/Response logging ──────────────────────────────
    @app.after_request
    def log_request(response):
        """Log every request with method, path, status, duration, and IP."""
        # Skip static files and health checks in logs
        if request.path.startswith("/static") or request.path == "/health":
            return response

        duration_ms = 0.0
        start = g.get("request_start_time")
        if start:
            duration_ms = (time.perf_counter() - start) * 1000

        logger.info(
            "[%s] %s %s -> %d | %.1fms | ip=%s",
            getattr(g, "request_id", "?"),
            request.method,
            request.path,
            response.status_code,
            duration_ms,
            request.remote_addr,
        )
        return response

    logger.debug("Security middleware registered")
