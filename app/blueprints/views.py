"""
Views blueprint — serves HTML pages (Jinja2 templates).

Separates page rendering (GET HTML) from API endpoints (JSON).
Handles session-based auth state for template rendering.
"""

import logging

from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

logger = logging.getLogger("women_safety.blueprints.views")

views_bp = Blueprint(
    "views",
    __name__,
    template_folder="../templates",
)


# ── Helpers ──────────────────────────────────────────────

def _is_logged_in():
    return "user" in session and "access_token" in session


def _require_login():
    """Redirect to login if not authenticated."""
    if not _is_logged_in():
        flash("Please log in to continue.", "warning")
        return redirect(url_for("views.login"))
    return None


def _require_admin():
    """Redirect if not an admin user."""
    redir = _require_login()
    if redir:
        return redir
    if session.get("user", {}).get("role") != "admin":
        flash("Access denied. Admin privileges required.", "error")
        return redirect(url_for("views.user_dashboard"))
    return None


# ── Public Pages ─────────────────────────────────────────

@views_bp.route("/")
def index():
    """Landing page — redirects to dashboard if logged in."""
    if _is_logged_in():
        return redirect(url_for("views.user_dashboard"))
    return render_template("index.html")


@views_bp.route("/login", methods=["GET"])
def login():
    if _is_logged_in():
        return redirect(url_for("views.user_dashboard"))
    return render_template("auth/login.html")


@views_bp.route("/register", methods=["GET"])
def register():
    if _is_logged_in():
        return redirect(url_for("views.user_dashboard"))
    return render_template("auth/register.html")


@views_bp.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("views.login"))


# ── User Pages ───────────────────────────────────────────

@views_bp.route("/dashboard")
def user_dashboard():
    redir = _require_login()
    if redir:
        return redir
    return render_template("user/dashboard.html")


# ── Admin Pages ──────────────────────────────────────────

@views_bp.route("/admin")
def admin_dashboard():
    redir = _require_admin()
    if redir:
        return redir
    return render_template("admin/dashboard.html")


# ── PWA Offline Fallback ─────────────────────────────────

@views_bp.route("/offline")
def offline():
    """Offline fallback page — served from service worker cache."""
    return render_template("offline.html")

