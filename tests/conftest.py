"""
Pytest fixtures for the Women Safety test suite.

Provides:
    - app: Flask application configured for testing
    - client: Flask test client for HTTP requests
    - db_session: Clean database session per test
    - auth_headers: Helper to generate JWT headers for authenticated requests
"""

import pytest
from flask_jwt_extended import create_access_token

from app import create_app
from app.extensions import db as _db
from config.settings import TestingConfig


@pytest.fixture(scope="session")
def app():
    """Create a Flask application configured for testing."""
    application = create_app(TestingConfig)
    yield application


@pytest.fixture(scope="function")
def db_session(app):
    """
    Provide a clean database for each test function.

    Creates all tables before the test and drops them after.
    """
    with app.app_context():
        _db.create_all()
        yield _db
        _db.session.rollback()
        _db.drop_all()


@pytest.fixture(scope="function")
def client(app, db_session):
    """Flask test client with a clean database."""
    with app.test_client() as test_client:
        with app.app_context():
            yield test_client


@pytest.fixture()
def auth_headers(app):
    """
    Factory fixture to generate Authorization headers with a valid JWT.

    Usage:
        def test_protected_route(client, auth_headers):
            headers = auth_headers(user_id=1)
            response = client.get("/api/auth/me", headers=headers)
    """
    def _make_headers(user_id: int) -> dict:
        with app.app_context():
            token = create_access_token(identity=str(user_id))
            return {"Authorization": f"Bearer {token}"}
    return _make_headers


# ── Sample data helpers ──────────────────────────────────────

VALID_USER = {
    "name": "Priya Sharma",
    "email": "priya@example.com",
    "password": "SecureP@ss1",
    "phone": "+919876543210",
}

VALID_USER_2 = {
    "name": "Anita Desai",
    "email": "anita@example.com",
    "password": "Str0ng!Pass",
    "phone": "+919876543211",
}
