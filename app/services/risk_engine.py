"""
Risk Scoring Engine — core intelligence of the alert system.

Computes a 0-100 risk score using 5 weighted factors:

    FACTOR              WEIGHT    MAX PTS
    Time of Day         0.25      25
    Alert Frequency     0.25      25
    Location History    0.25      25
    Alert Age           0.15      15
    Speed Anomaly       0.10      10
    TOTAL               1.00      100

Severity mapping:  0-29=LOW, 30-54=MEDIUM, 55-79=HIGH, 80-100=CRITICAL
"""

import logging
import math
from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models.alert import Alert
from app.models.location import LocationPing
from app.models.risk import RiskScore
from app.utils.datetime_helpers import ensure_aware

logger = logging.getLogger("women_safety.services.risk_engine")

W_TIME = 0.25
W_FREQ = 0.25
W_LOC = 0.25
W_AGE = 0.15
W_SPEED = 0.10

TIME_RISK_MAP = {
    0: 95, 1: 100, 2: 100, 3: 95, 4: 85,
    5: 60, 6: 40, 7: 20, 8: 15, 9: 10,
    10: 10, 11: 10, 12: 10, 13: 10, 14: 10,
    15: 15, 16: 15, 17: 20, 18: 30, 19: 40,
    20: 55, 21: 65, 22: 75, 23: 85,
}

FREQ_THRESHOLDS = [
    (10, 100), (5, 85), (3, 65), (2, 45), (1, 25), (0, 0),
]

SEVERITY_MAP = [(80, "critical"), (55, "high"), (30, "medium"), (0, "low")]


def compute_risk_score(user_id, latitude, longitude, alert_time=None):
    """Compute, persist, and return a RiskScore for the given context."""
    if alert_time is None:
        alert_time = datetime.now(timezone.utc)
    if alert_time.tzinfo is None:
        alert_time = alert_time.replace(tzinfo=timezone.utc)

    factors = _compute_factors(user_id, latitude, longitude, alert_time)

    total = 0.0
    for f in factors.values():
        w = f["score"] * f["weight"]
        f["weighted_score"] = round(w, 2)
        total += w

    final = max(0, min(100, round(total)))
    severity = next(s for t, s in SEVERITY_MAP if final >= t)

    rs = RiskScore(user_id=user_id, score=final, severity=severity, computed_at=alert_time)
    rs.factors = factors
    db.session.add(rs)
    db.session.flush()

    logger.info("Risk: user=%d score=%d severity=%s", user_id, final, severity)
    return rs


def compute_risk_preview(user_id, latitude, longitude, alert_time=None):
    """
    Compute a risk score WITHOUT persisting to the database.

    Returns (score: int, severity: str) tuple.
    Used by the recalculation task to avoid create-then-delete churn
    when the score hasn't changed meaningfully (finding 7.2).
    """
    if alert_time is None:
        alert_time = datetime.now(timezone.utc)
    if alert_time.tzinfo is None:
        alert_time = alert_time.replace(tzinfo=timezone.utc)

    factors = _compute_factors(user_id, latitude, longitude, alert_time)

    total = 0.0
    for f in factors.values():
        w = f["score"] * f["weight"]
        f["weighted_score"] = round(w, 2)
        total += w

    final = max(0, min(100, round(total)))
    severity = next(s for t, s in SEVERITY_MAP if final >= t)
    return final, severity, factors


def _compute_factors(user_id, latitude, longitude, alert_time):
    """Compute all 5 risk factors (shared by both compute and preview)."""
    return {
        "time_of_day": _score_time_of_day(alert_time),
        "alert_frequency": _score_alert_frequency(user_id, alert_time),
        "location_history": _score_location_history(user_id, latitude, longitude),
        "alert_age": _score_alert_age(user_id, alert_time),
        "speed_anomaly": _score_speed_anomaly(user_id, alert_time),
    }


# ── Factor 1: Time of Day (weight=0.25) ─────────────────────
# Late night 11PM-4AM = highest risk; daytime 8AM-5PM = lowest.

def _score_time_of_day(alert_time):
    hour = alert_time.hour
    raw = TIME_RISK_MAP.get(hour, 50)
    label = "High risk" if raw >= 70 else "Moderate" if raw >= 30 else "Low risk"
    return {"score": raw, "weight": W_TIME, "detail": f"Hour {hour:02d}:00 - {label} period"}


# ── Factor 2: Alert Frequency (weight=0.25) ──────────────────
# Counts user's alerts in last 24h. More alerts = escalating danger.

def _score_alert_frequency(user_id, alert_time):
    window = alert_time - timedelta(hours=24)
    count = Alert.query.filter(
        Alert.user_id == user_id,
        Alert.triggered_at >= window,
        Alert.triggered_at < alert_time,
    ).count()
    raw = next(s for t, s in FREQ_THRESHOLDS if count >= t)
    return {"score": raw, "weight": W_FREQ, "detail": f"{count} alert(s) in past 24h"}


# ── Factor 3: Location History (weight=0.25) ─────────────────
# Distance from user's usual location centroid.
# Far from home base = unfamiliar/risky territory.

def _score_location_history(user_id, latitude, longitude):
    # Optimised: only fetch lat/lng columns instead of full ORM objects (finding 5.4)
    pings = db.session.query(
        LocationPing.latitude, LocationPing.longitude
    ).filter(
        LocationPing.user_id == user_id
    ).order_by(
        LocationPing.timestamp.desc()
    ).limit(50).all()

    if not pings:
        return {"score": 50, "weight": W_LOC, "detail": "No location history - moderate default"}

    avg_lat = sum(p.latitude for p in pings) / len(pings)
    avg_lng = sum(p.longitude for p in pings) / len(pings)
    dist = _haversine(latitude, longitude, avg_lat, avg_lng)

    if dist < 1:
        raw, lbl = 10, "familiar"
    elif dist < 5:
        raw, lbl = 30, "somewhat familiar"
    elif dist < 15:
        raw, lbl = 55, "unfamiliar territory"
    elif dist < 50:
        raw, lbl = 80, "far from home base"
    else:
        raw, lbl = 95, "very far - possible forced travel"
    return {"score": raw, "weight": W_LOC, "detail": f"{dist:.1f} km from usual area - {lbl}"}


# ── Factor 4: Alert Age / Recency (weight=0.15) ─────────────
# Time since last alert. Very recent = escalating emergency.

def _score_alert_age(user_id, alert_time):
    last = Alert.query.filter(
        Alert.user_id == user_id, Alert.triggered_at < alert_time,
    ).order_by(Alert.triggered_at.desc()).first()

    if not last:
        return {"score": 5, "weight": W_AGE, "detail": "No prior alerts - isolated incident"}

    mins = (alert_time - ensure_aware(last.triggered_at)).total_seconds() / 60.0
    if mins < 5:
        raw, d = 100, f"{mins:.0f} min ago - ACTIVE EMERGENCY"
    elif mins < 30:
        raw, d = 75, f"{mins:.0f} min ago - recent repeat"
    elif mins < 60:
        raw, d = 50, f"{mins:.0f} min ago - moderately recent"
    elif mins < 360:
        raw, d = 30, f"{mins/60:.1f} hours ago - same day"
    elif mins < 1440:
        raw, d = 15, f"{mins/60:.1f} hours ago - within 24h"
    else:
        raw, d = 5, f"{mins/1440:.1f} days ago - isolated"
    return {"score": raw, "weight": W_AGE, "detail": d}


# ── Factor 5: Speed Anomaly (weight=0.10) ────────────────────
# Unusual speed from location pings signals danger:
#   stationary=captivity, vehicle speed=forced transit.

def _score_speed_anomaly(user_id, alert_time):
    pings = LocationPing.query.filter(
        LocationPing.user_id == user_id, LocationPing.timestamp <= alert_time,
    ).order_by(LocationPing.timestamp.desc()).limit(5).all()

    if len(pings) < 2:
        return {"score": 30, "weight": W_SPEED, "detail": "Insufficient data for speed analysis"}

    speeds = []
    for i in range(len(pings) - 1):
        p1, p2 = pings[i], pings[i + 1]
        dist_m = _haversine(p1.latitude, p1.longitude, p2.latitude, p2.longitude) * 1000
        dt = abs((ensure_aware(p1.timestamp) - ensure_aware(p2.timestamp)).total_seconds())
        if dt > 0:
            speeds.append(dist_m / dt)

    if not speeds:
        return {"score": 30, "weight": W_SPEED, "detail": "Cannot compute speed"}

    eff = max(sum(speeds) / len(speeds), max(speeds) * 0.7)

    if eff < 0.5:
        raw, d = 40, f"Stationary ({eff:.1f} m/s) - possible captivity"
    elif eff < 2:
        raw, d = 10, f"Walking ({eff:.1f} m/s)"
    elif eff < 5:
        raw, d = 20, f"Jogging ({eff:.1f} m/s)"
    elif eff < 10:
        raw, d = 50, f"Running ({eff:.1f} m/s) - fleeing"
    elif eff < 30:
        raw, d = 70, f"Vehicle ({eff:.1f} m/s) - forced transit"
    else:
        raw, d = 90, f"Extreme ({eff:.1f} m/s) - high-speed"
    return {"score": raw, "weight": W_SPEED, "detail": d}


# ── Haversine ────────────────────────────────────────────────

def _haversine(lat1, lon1, lat2, lon2):
    """Great-circle distance in km between two GPS points."""
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
