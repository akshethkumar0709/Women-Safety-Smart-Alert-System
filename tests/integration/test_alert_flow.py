"""
Integration tests for the alert system.

Covers:
    - Alert creation (happy path + validation errors)
    - Risk scoring integration
    - Alert retrieval (by ID, active, history)
    - Alert lifecycle (acknowledge, resolve)
    - Geolocation validation
"""

import json
from datetime import datetime, timedelta, timezone

from tests.conftest import VALID_USER


def _register_and_get_token(client):
    """Helper: register a user and return access token."""
    resp = client.post(
        "/api/auth/register",
        data=json.dumps(VALID_USER),
        content_type="application/json",
    )
    return resp.get_json()["data"]["access_token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


VALID_ALERT = {
    "latitude": 28.6139,
    "longitude": 77.2090,
    "description": "Being followed near metro station",
    "alert_type": "sos",
    "location_accuracy": 15.0,
}


class TestAlertCreation:
    """POST /api/alert"""

    def test_create_alert_success(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        data = resp.get_json()

        assert resp.status_code == 201
        assert data["success"] is True
        assert data["data"]["alert"]["status"] == "triggered"
        assert data["data"]["alert"]["latitude"] == 28.6139
        assert data["data"]["alert"]["longitude"] == 77.2090
        assert data["data"]["alert"]["alert_id"].startswith("ALT-")
        assert data["data"]["alert"]["risk_score"] is not None
        assert data["data"]["alert"]["severity"] in ("low", "medium", "high", "critical")

    def test_create_alert_minimal(self, client):
        """Only lat/lng required."""
        token = _register_and_get_token(client)
        payload = {"latitude": 19.0760, "longitude": 72.8777}
        resp = client.post("/api/alert", data=json.dumps(payload), headers=_auth(token))
        assert resp.status_code == 201

    def test_create_alert_missing_latitude(self, client):
        token = _register_and_get_token(client)
        payload = {"longitude": 77.2090}
        resp = client.post("/api/alert", data=json.dumps(payload), headers=_auth(token))
        assert resp.status_code == 422
        assert "Latitude" in str(resp.get_json()["details"])

    def test_create_alert_missing_longitude(self, client):
        token = _register_and_get_token(client)
        payload = {"latitude": 28.6139}
        resp = client.post("/api/alert", data=json.dumps(payload), headers=_auth(token))
        assert resp.status_code == 422

    def test_create_alert_invalid_latitude(self, client):
        token = _register_and_get_token(client)
        payload = {"latitude": 999, "longitude": 77.2090}
        resp = client.post("/api/alert", data=json.dumps(payload), headers=_auth(token))
        assert resp.status_code == 422

    def test_create_alert_invalid_alert_type(self, client):
        token = _register_and_get_token(client)
        payload = {"latitude": 28.6, "longitude": 77.2, "alert_type": "invalid"}
        resp = client.post("/api/alert", data=json.dumps(payload), headers=_auth(token))
        assert resp.status_code == 422

    def test_create_alert_unauthenticated(self, client):
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), content_type="application/json")
        assert resp.status_code == 401


class TestRiskScoring:
    """Verify risk score is computed and attached to alerts."""

    def test_risk_score_attached(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        alert = resp.get_json()["data"]["alert"]

        assert alert["risk_score"] is not None
        assert 0 <= alert["risk_score"]["score"] <= 100
        assert alert["risk_score"]["severity"] in ("low", "medium", "high", "critical")
        assert "factors" in alert["risk_score"]

    def test_risk_factors_present(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        factors = resp.get_json()["data"]["alert"]["risk_score"]["factors"]

        expected_factors = ["time_of_day", "alert_frequency", "location_history", "alert_age", "speed_anomaly"]
        for f in expected_factors:
            assert f in factors, f"Missing factor: {f}"
            assert "score" in factors[f]
            assert "weight" in factors[f]
            assert "detail" in factors[f]

    def test_frequency_increases_score(self, client):
        """Multiple alerts should increase the alert_frequency factor."""
        token = _register_and_get_token(client)

        # First alert
        r1 = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        score1 = r1.get_json()["data"]["alert"]["risk_score"]["score"]

        # Second alert
        r2 = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        score2 = r2.get_json()["data"]["alert"]["risk_score"]["score"]

        # The second alert should have a higher or equal score
        assert score2 >= score1


class TestAlertRetrieval:
    """GET endpoints for alerts."""

    def test_get_alert_by_id(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        resp = client.get(f"/api/alert/{alert_id}", headers=_auth(token))
        assert resp.status_code == 200
        assert resp.get_json()["data"]["alert"]["alert_id"] == alert_id

    def test_get_alert_not_found(self, client):
        token = _register_and_get_token(client)
        resp = client.get("/api/alert/ALT-NONEXISTENT", headers=_auth(token))
        assert resp.status_code == 404

    def test_active_alerts(self, client):
        token = _register_and_get_token(client)
        client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))

        resp = client.get("/api/alert/active", headers=_auth(token))
        assert resp.status_code == 200
        data = resp.get_json()["data"]
        assert len(data["alerts"]) >= 1

    def test_alert_history(self, client):
        token = _register_and_get_token(client)
        client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))

        resp = client.get("/api/alert/history", headers=_auth(token))
        assert resp.status_code == 200
        assert resp.get_json()["data"]["count"] >= 1


class TestAlertLifecycle:
    """PATCH endpoints for alert state transitions."""

    def test_acknowledge_alert(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        resp = client.patch(f"/api/alert/{alert_id}/acknowledge", headers=_auth(token))
        assert resp.status_code == 200
        assert resp.get_json()["data"]["alert"]["status"] == "acknowledged"

    def test_resolve_alert(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        resp = client.patch(
            f"/api/alert/{alert_id}/resolve",
            data=json.dumps({"false_alarm": False}),
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["alert"]["status"] == "resolved"

    def test_dismiss_false_alarm(self, client):
        token = _register_and_get_token(client)
        resp = client.post("/api/alert", data=json.dumps(VALID_ALERT), headers=_auth(token))
        alert_id = resp.get_json()["data"]["alert"]["alert_id"]

        resp = client.patch(
            f"/api/alert/{alert_id}/resolve",
            data=json.dumps({"false_alarm": True}),
            headers=_auth(token),
        )
        assert resp.status_code == 200
        assert resp.get_json()["data"]["alert"]["status"] == "false_alarm"

    def test_acknowledge_nonexistent(self, client):
        token = _register_and_get_token(client)
        resp = client.patch("/api/alert/ALT-FAKE123/acknowledge", headers=_auth(token))
        assert resp.status_code == 404
