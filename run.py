"""
Application entry point.

Usage:
    flask run                  # development server
    gunicorn "run:app"         # production (Gunicorn)

The `app` variable at module-level is consumed by both
Flask CLI and Gunicorn.
"""

from app import create_app
from app.extensions import db

app = create_app()


@app.cli.command("init-db")
def init_db():
    """Create all database tables (for quick local setup without migrations)."""
    with app.app_context():
        db.create_all()
        print("[OK] Database tables created.")


@app.cli.command("drop-db")
def drop_db():
    """Drop all database tables (DESTRUCTIVE — development only)."""
    with app.app_context():
        db.drop_all()
        print("[OK] Database tables dropped.")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
