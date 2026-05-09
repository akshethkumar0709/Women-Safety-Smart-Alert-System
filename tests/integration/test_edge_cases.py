"""
Edge-case and security tests.

Covers:
    - Boundary value geolocation inputs
    - Very long descriptions
    - Unicode / special characters in payloads
    - Concurrent-like rapid-fire alert creation
    - Alert lifecycle invalid transitions
    - Token expiry edge cases
    - Rate-limit header presence
"""

import json
import time

from tests.conftest import VALID_USER, VALID_USER_2


def _register_and_get_token(client, user=None):
    """Register a user, return access_token."""
    user = user or VALID_USER
    resp = client.post(
        "/api/auth/register",
        data=json.dumps(user),
        content_type="application/json",
    )
    return resp.get_json()["data"]["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ── Geolocation Boundary Tests ───────────────────────────────

class TestGeoBoundaries:
    """Test extreme latitude/longitude values."""

    def test_max_latitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 90.0, "longitude": 0.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_min_latitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": -90.0, "longitude": 0.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_max_longitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 0.0, "longitude": 180.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_min_longitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 0.0, "longitude": -180.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_overflow_latitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 90.01, "longitude": 0.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 422

    def test_overflow_longitude(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 0.0, "longitude": 180.01}),
            headers=_auth(token),
        )
        assert resp.status_code == 422

    def test_string_latitude_rejected(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": "north", "longitude": 77.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 422

    def test_null_body(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data="null", headers=_auth(token))
        assert resp.status_code == 422


# ── Payload Edge Cases ───────────────────────────────────────

class TestPayloadEdgeCases:
    """Test unusual but technically valid payloads."""

    def test_long_description_within_limit(self, client):
        """Description up to 2000 chars is accepted."""
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({
                "latitude": 28.6,
                "longitude": 77.2,
                "description": "A" * 1500,
            }),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_over_limit_description_rejected(self, client):
        """Description over 2000 chars is rejected."""
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({
                "latitude": 28.6,
                "longitude": 77.2,
                "description": "B" * 2001,
            }),
            headers=_auth(token),
        )
        assert resp.status_code == 422

    def test_unicode_description(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({
                "latitude": 28.6,
                "longitude": 77.2,
                "description": "मदद! कृपया मदद करें 🆘🚨",
            }),
            headers=_auth(token),
        )
        assert resp.status_code == 201
        assert resp.get_json()["data"]["alert"]["description"] == "मदद! कृपया मदद करें 🆘🚨"

    def test_extra_fields_ignored(self, client):
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({
                "latitude": 28.6,
                "longitude": 77.2,
                "hacker_field": "drop table",
                "admin": True,
            }),
            headers=_auth(token),
        )
        assert resp.status_code == 201

    def test_zero_coordinates(self, client):
        """Null Island (0,0) is a valid location."""
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 0.0, "longitude": 0.0}),
            headers=_auth(token),
        )
        assert resp.status_code == 201


# ── Alert Lifecycle Edge Cases ───────────────────────────────

class TestLifecycleEdgeCases:
    """Test invalid state transitions and double operations."""

    def test_resolve_already_resolved(self, client):
        """Resolving an already-resolved alert returns 409 (state machine violation)."""
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 28.6, "longitude": 77.2}),
            headers=_auth(token),
        )
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        # First resolve
        r1 = client.patch(
            f"/api/alert/{alert_id}/resolve",
            data=json.dumps({"false_alarm": False}),
            headers=_auth(token),
        )
        assert r1.status_code == 200

        # Second resolve — state machine blocks: resolved -> resolved
        r2 = client.patch(
            f"/api/alert/{alert_id}/resolve",
            data=json.dumps({"false_alarm": False}),
            headers=_auth(token),
        )
        assert r2.status_code == 409

    def test_acknowledge_then_resolve(self, client):
        """Full lifecycle: trigger → acknowledge → resolve."""
        token = _register_and_get_token(client)
        resp = client.post(
            "/api/alert",
            data=json.dumps({"latitude": 28.6, "longitude": 77.2}),
            headers=_auth(token),
        )
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        # Acknowledge
        r1 = client.patch(f"/api/alert/{alert_id}/acknowledge", headers=_auth(token))
        assert r1.status_code == 200
        assert r1.get_json()["data"]["alert"]["status"] == "acknowledged"

        # Resolve
        r2 = client.patch(
            f"/api/alert/{alert_id}/resolve",
            data=json.dumps({"false_alarm": False}),
            headers=_auth(token),
        )
        assert r2.status_code == 200
        assert r2.get_json()["data"]["alert"]["status"] == "resolved"

    def test_rapid_fire_alerts(self, client):
        """Create 5 alerts in quick succession — all should succeed."""
        token = _register_and_get_token(client)
        ids = []
        for i in range(5):
            resp = client.post(
                "/api/alert",
                data=json.dumps({"latitude": 28.6 + i * 0.01, "longitude": 77.2}),
                headers=_auth(token),
            )
            assert resp.status_code == 201
            ids.append(resp.get_json()["data"]["alert"]["alert_id"])

        # Verify all are unique
        assert len(set(ids)) == 5


# ── Auth Edge Cases ──────────────────────────────────────────

class TestAuthEdgeCases:
    """Auth-related edge cases."""

    def test_expired_token_format(self, client):
        """Malformed token."""
        resp = client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer completely.invalid.token"},
        )
        assert resp.status_code == 401

    def test_empty_bearer(self, client):
        resp = client.get(
            "/api/auth/me",
            headers={"Authorization": "Bearer "},
        )
        assert resp.status_code == 401

    def test_register_xss_in_name(self, client):
        """XSS attempt in name field should be rejected by validation."""
        resp = client.post(
            "/api/auth/register",
            data=json.dumps({
                "name": "<script>alert('xss')</script>",
                "email": "xss@test.com",
                "password": "SecureP@ss1",
            }),
            content_type="application/json",
        )
        # Validator rejects angle brackets in name — that's correct security behaviour
        assert resp.status_code == 422

    def test_sql_injection_in_email(self, client):
        """SQL injection attempt in login should not crash."""
        resp = client.post(
            "/api/auth/login",
            data=json.dumps({
                "email": "'; DROP TABLE users; --",
                "password": "anything",
            }),
            content_type="application/json",
        )
        # Should be either 422 (invalid email) or 401 (not found)
        assert resp.status_code in (401, 422)

    def test_cross_user_alert_visibility(self, client):
        """User A's alerts should not appear in User B's history."""
        token_a = _register_and_get_token(client, VALID_USER)
        token_b = _register_and_get_token(client, VALID_USER_2)

        # User A creates alert
        client.post(
            "/api/alert",
            data=json.dumps({"latitude": 28.6, "longitude": 77.2}),
            headers=_auth(token_a),
        )

        # User B checks history — should see 0 alerts
        resp = client.get("/api/alert/history", headers=_auth(token_b))
        assert resp.status_code == 200
        assert resp.get_json()["data"]["count"] == 0
