"""
core/exceptions.py

Custom DRF exception handler.

Normalises ALL error responses into a consistent envelope:

  {
    "error": true,
    "code":  "validation_error",      // machine-readable
    "detail": "...",                  // human-readable summary (optional)
    "fields": {                       // present for validation errors only
      "email": ["This field is required."],
      ...
    }
  }

Why not use DRF's default?
  The default mixes list/dict/string shapes depending on the exception type,
  which makes frontend error handling brittle.  One envelope, always.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.exceptions import (
    ValidationError,
    AuthenticationFailed,
    NotAuthenticated,
    PermissionDenied,
)


def custom_exception_handler(exc, context) -> Response | None:
    # Let DRF do its standard processing first.
    response = drf_exception_handler(exc, context)

    if response is None:
        # Unhandled exception — Django's 500 machinery takes over.
        return None

    # ---------------------------------------------------------------
    # Normalise into our envelope.
    # ---------------------------------------------------------------
    original = response.data
    code     = getattr(exc, "default_code", "error")

    envelope: dict = {"error": True, "code": code}

    if isinstance(exc, ValidationError):
        envelope["code"] = "validation_error"
        # DRF puts field errors in a dict, non-field errors under
        # "non_field_errors".  Separate them cleanly.
        if isinstance(original, dict):
            non_field = original.pop("non_field_errors", None)
            if non_field:
                envelope["detail"] = (
                    non_field[0] if len(non_field) == 1 else non_field
                )
            if original:
                envelope["fields"] = _stringify(original)
        elif isinstance(original, list):
            envelope["detail"] = original[0] if len(original) == 1 else original

    elif isinstance(exc, NotAuthenticated):
        envelope["code"]   = "not_authenticated"
        envelope["detail"] = str(exc.detail)

    elif isinstance(exc, AuthenticationFailed):
        envelope["code"]   = "authentication_failed"
        envelope["detail"] = str(exc.detail)

    elif isinstance(exc, PermissionDenied):
        envelope["code"]   = "permission_denied"
        envelope["detail"] = str(exc.detail)

    else:
        # Catch-all for other DRF exceptions (throttle, method not allowed, etc.)
        detail = original.get("detail", original) if isinstance(original, dict) else original
        envelope["detail"] = str(detail)

    response.data = envelope
    return response


def _stringify(data):
    """Recursively coerce ErrorDetail lists to plain strings/lists."""
    if isinstance(data, list):
        items = [str(i) for i in data]
        return items[0] if len(items) == 1 else items
    if isinstance(data, dict):
        return {k: _stringify(v) for k, v in data.items()}
    return str(data)