"""
Standardised API response helpers.

Provides a single source of truth for the JSON response envelope,
eliminating the risk of shape drift across blueprints.

Every API response follows this structure:
    {
        "success": true/false,
        "message": "...",          // optional
        "data":    { ... },        // optional, present on success
        "error":   "ErrorType",    // optional, present on failure
        "details": [ ... ],        // optional, validation errors
    }
"""

from flask import jsonify


def api_success(data=None, message=None, status_code=200):
    """
    Build a successful JSON response.

    Args:
        data:        Payload dict (optional).
        message:     Human-readable success message (optional).
        status_code: HTTP status code (default 200).

    Returns:
        Flask Response tuple (response, status_code).
    """
    body = {"success": True}
    if message:
        body["message"] = message
    if data is not None:
        body["data"] = data
    return jsonify(body), status_code


def api_error(error, message, status_code=400, details=None):
    """
    Build an error JSON response.

    Args:
        error:       Short error type string (e.g. "Validation Error").
        message:     Human-readable description.
        status_code: HTTP status code (default 400).
        details:     Optional list of specific error strings.

    Returns:
        Flask Response tuple (response, status_code).
    """
    body = {
        "success": False,
        "error": error,
        "message": message,
    }
    if details:
        body["details"] = details
    return jsonify(body), status_code
