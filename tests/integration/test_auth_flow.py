"""
Integration tests for the authentication flow.

Covers:
    - User registration (happy path + validation + duplicate)
    - User login (happy path + wrong password + nonexistent email)
    - Token refresh
    - Protected /me endpoint
"""

import json

from tests.conftest import VALID_USER, VALID_USER_2


class TestRegistration:
    """POST /api/auth/register"""

    def test_register_success(self, client):
        """Valid registration returns 201 with user data and tokens."""
        response = client.post(
            "/api/auth/register",
            data=json.dumps(VALID_USER),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 201
        assert data["success"] is True
        assert data["data"]["user"]["email"] == VALID_USER["email"]
        assert data["data"]["user"]["name"] == VALID_USER["name"]
        assert "access_token" in data["data"]
        assert "refresh_token" in data["data"]
        # Password hash must NOT be in the response
        assert "password_hash" not in data["data"]["user"]
        assert "password" not in data["data"]["user"]

    def test_register_duplicate_email(self, client):
        """Registering with an existing email returns 409."""
        # First registration
        client.post(
            "/api/auth/register",
            data=json.dumps(VALID_USER),
            content_type="application/json",
        )
        # Duplicate registration
        response = client.post(
            "/api/auth/register",
            data=json.dumps(VALID_USER),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 409
        assert data["success"] is False

    def test_register_missing_name(self, client):
        """Missing name returns 422."""
        payload = {
            "email": "test@example.com",
            "password": "SecureP@ss1",
        }
        response = client.post(
            "/api/auth/register",
            data=json.dumps(payload),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False
        assert any("Name" in e for e in data["details"])

    def test_register_missing_email(self, client):
        """Missing email returns 422."""
        payload = {
            "name": "Test User",
            "password": "SecureP@ss1",
        }
        response = client.post(
            "/api/auth/register",
            data=json.dumps(payload),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False

    def test_register_weak_password(self, client):
        """Weak password returns 422 with specific errors."""
        payload = {
            "name": "Test User",
            "email": "weak@example.com",
            "password": "short",
        }
        response = client.post(
            "/api/auth/register",
            data=json.dumps(payload),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False
        assert len(data["details"]) >= 1

    def test_register_invalid_email_format(self, client):
        """Invalid email format returns 422."""
        payload = {
            "name": "Test User",
            "email": "not-an-email",
            "password": "SecureP@ss1",
        }
        response = client.post(
            "/api/auth/register",
            data=json.dumps(payload),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False

    def test_register_empty_body(self, client):
        """Empty request body returns 422."""
        response = client.post(
            "/api/auth/register",
            data="{}",
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False


class TestLogin:
    """POST /api/auth/login"""

    def _register_user(self, client, user_data=None):
        """Helper to register a user before login tests."""
        client.post(
            "/api/auth/register",
            data=json.dumps(user_data or VALID_USER),
            content_type="application/json",
        )

    def test_login_success(self, client):
        """Valid login returns 200 with user data and tokens."""
        self._register_user(client)

        response = client.post(
            "/api/auth/login",
            data=json.dumps({
                "email": VALID_USER["email"],
                "password": VALID_USER["password"],
            }),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 200
        assert data["success"] is True
        assert data["data"]["user"]["email"] == VALID_USER["email"]
        assert "access_token" in data["data"]
        assert "refresh_token" in data["data"]

    def test_login_wrong_password(self, client):
        """Wrong password returns 401."""
        self._register_user(client)

        response = client.post(
            "/api/auth/login",
            data=json.dumps({
                "email": VALID_USER["email"],
                "password": "WrongPassword1!",
            }),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 401
        assert data["success"] is False
        # Must NOT reveal whether the email exists
        assert "Invalid email or password" in data["message"]

    def test_login_nonexistent_email(self, client):
        """Nonexistent email returns 401 with same message (no enumeration)."""
        response = client.post(
            "/api/auth/login",
            data=json.dumps({
                "email": "ghost@example.com",
                "password": "SomePassword1!",
            }),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 401
        assert "Invalid email or password" in data["message"]

    def test_login_missing_fields(self, client):
        """Missing fields returns 422."""
        response = client.post(
            "/api/auth/login",
            data=json.dumps({}),
            content_type="application/json",
        )
        data = response.get_json()

        assert response.status_code == 422
        assert data["success"] is False


class TestTokenRefresh:
    """POST /api/auth/refresh"""

    def test_refresh_token(self, client):
        """Valid refresh token returns a new access token."""
        # Register to get tokens
        reg_response = client.post(
            "/api/auth/register",
            data=json.dumps(VALID_USER),
            content_type="application/json",
        )
        refresh_token = reg_response.get_json()["data"]["refresh_token"]

        # Use refresh token
        response = client.post(
            "/api/auth/refresh",
            headers={"Authorization": f"Bearer {refresh_token}"},
        )
        data = response.get_json()

        assert response.status_code == 200
        assert data["success"] is True
        assert "access_token" in data["data"]

    def test_refresh_without_token(self, client):
        """Missing refresh token returns 401."""
        response = client.post("/api/auth/refresh")
        assert response.status_code == 401


class TestProtectedEndpoint:
    """GET /api/auth/me"""

    def test_me_authenticated(self, client):
        """Authenticated request returns user profile."""
        # Register to get access token
        reg_response = client.post(
            "/api/auth/register",
            data=json.dumps(VALID_USER),
            content_type="application/json",
        )
        access_token = reg_response.get_json()["data"]["access_token"]

        response = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        data = response.get_json()

        assert response.status_code == 200
        assert data["success"] is True
        assert data["data"]["user"]["email"] == VALID_USER["email"]

    def test_me_unauthenticated(self, client):
        """Request without token returns 401."""
        response = client.get("/api/auth/me")
        assert response.status_code == 401

    def test_me_invalid_token(self, client):
        """Request with garbage token returns 401."""
        response = client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer this.is.not.valid"},
        )
        assert response.status_code == 401


class TestHealthCheck:
    """GET /health"""

    def test_health_check(self, client):
        """Health check returns 200 with dependency checks."""
        response = client.get("/health")
        data = response.get_json()

        assert response.status_code == 200
        assert data["status"] == "healthy"
        assert "checks" in data
        assert data["checks"]["database"] == "connected"

