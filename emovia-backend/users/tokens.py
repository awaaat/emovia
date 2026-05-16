"""
users/tokens.py

Two categories of tokens:

1. JWT (access + refresh) via djangorestframework-simplejwt.
   Extra claims embedded so the frontend avoids a /me round-trip on login.

2. Signed single-use tokens (email verification, password reset) via
   Django's built-in signing framework.
   No database storage needed — expiry and integrity are in the signature.

Exception hierarchy
-------------------
TokenError
  ├── TokenExpiredError   — valid signature but past max_age
  └── TokenInvalidError   — bad signature, tampered, or user not found
"""
from __future__ import annotations

import logging

from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Exception hierarchy
# ---------------------------------------------------------------------------

class TokenError(Exception):
    """Base for all token errors."""


class TokenExpiredError(TokenError):
    """Raised when a signed token's max_age has elapsed."""
    default_message = (
        "This link has expired. Please request a new one."
    )

    def __init__(self, message: str | None = None):
        super().__init__(message or self.default_message)


class TokenInvalidError(TokenError):
    """Raised when a signed token is malformed, tampered, or already used."""
    default_message = (
        "This link is invalid or has already been used. Please request a new one."
    )

    def __init__(self, message: str | None = None):
        super().__init__(message or self.default_message)


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def generate_tokens_for_user(user) -> dict[str, str]:
    """
    Return {'access': '...', 'refresh': '...'} with extra claims baked in.
    Avoids a separate /me call immediately after login.
    """
    refresh = RefreshToken.for_user(user)

    for token in (refresh, refresh.access_token):
        token["role"]       = user.role
        token["email"]      = user.email
        token["is_verified"] = user.is_verified
        token["is_social"]  = user.is_social_account

    return {
        "refresh": str(refresh),
        "access":  str(refresh.access_token),
    }


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

_EMAIL_SALT    = "emovia:email-verification:v1"
_EMAIL_MAX_AGE = 60 * 60 * 24 * 3   # 3 days


def make_email_verification_token(user) -> str:
    """Signed token containing uid + Django password-hashed one-time token."""
    uid   = urlsafe_base64_encode(force_bytes(str(user.pk)))
    token = default_token_generator.make_token(user)
    return signing.dumps({"uid": uid, "token": token}, salt=_EMAIL_SALT)


def verify_email_verification_token(signed: str):
    """
    Validate and return the User.

    Raises
    ------
    TokenExpiredError  — signature is good but the 3-day window has passed.
    TokenInvalidError  — bad signature, tampered payload, or user not found.

    Note: the Django token (check_token) is invalidated once the user's
    password hash changes.  We do NOT change the password on verification,
    so clicking the link twice will succeed both times — the service layer
    handles the idempotent "already verified" case.
    """
    from users.models import User  # local import to avoid circular

    try:
        data = signing.loads(signed, salt=_EMAIL_SALT, max_age=_EMAIL_MAX_AGE)
    except signing.SignatureExpired:
        logger.info("Expired email verification token presented.")
        raise TokenExpiredError()
    except signing.BadSignature:
        logger.warning("Invalid email verification token presented.")
        raise TokenInvalidError()

    try:
        uid  = force_str(urlsafe_base64_decode(data["uid"]))
        user = User.objects.get(pk=uid)
    except (User.DoesNotExist, KeyError, ValueError, TypeError):
        raise TokenInvalidError()

    if not default_token_generator.check_token(user, data.get("token", "")):
        raise TokenInvalidError()

    return user


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------

_RESET_SALT    = "emovia:password-reset:v1"
_RESET_MAX_AGE = 60 * 60 * 2   # 2 hours — short window for security


def make_password_reset_token(user) -> str:
    uid   = urlsafe_base64_encode(force_bytes(str(user.pk)))
    token = default_token_generator.make_token(user)
    return signing.dumps({"uid": uid, "token": token}, salt=_RESET_SALT)


def verify_password_reset_token(signed: str):
    """
    Validate and return the User.

    Raises
    ------
    TokenExpiredError  — past the 2-hour window.
    TokenInvalidError  — bad / already-used token.

    Note: once `set_password` is called the user's password hash changes,
    which automatically invalidates any outstanding reset tokens for that
    account — a second attempt with the same link correctly yields
    TokenInvalidError.
    """
    from users.models import User  # local import to avoid circular

    try:
        data = signing.loads(signed, salt=_RESET_SALT, max_age=_RESET_MAX_AGE)
    except signing.SignatureExpired:
        logger.info("Expired password-reset token presented.")
        raise TokenExpiredError(
            "This password-reset link has expired. Please request a new one."
        )
    except signing.BadSignature:
        logger.warning("Invalid password-reset token presented.")
        raise TokenInvalidError()

    try:
        uid  = force_str(urlsafe_base64_decode(data["uid"]))
        user = User.objects.get(pk=uid)
    except (User.DoesNotExist, KeyError, ValueError, TypeError):
        raise TokenInvalidError()

    if not default_token_generator.check_token(user, data.get("token", "")):
        # Token has already been used (password was changed after it was issued).
        raise TokenInvalidError(
            "This link has already been used or is invalid. Please request a new one."
        )

    return user