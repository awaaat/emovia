"""
users/services/client_authentication.py

Authentication service for CLIENT accounts.

Covers:
  - Post-login response assembly
  - verify_client_email           (token decode + mark verified + confirmation email)
  - send_client_verification_confirmation  (called by view post-verify when the
    view handles decoding itself)
  - Resend verification email
  - Password change (authenticated)
  - Password reset request + confirm (unauthenticated)

Token decode contract
---------------------
verify_client_email() decodes the token AND marks is_verified in one call.
Alternatively, the view may decode the token itself and call
send_client_verification_confirmation() directly with the resolved User.
Both paths are supported — never double-decode.

All User lookups filter deleted_at__isnull=True to avoid sending email
to anonymised (deleted_xxx@emovia.invalid) addresses.
"""
from __future__ import annotations

import logging

from django.conf import settings
from rest_framework.exceptions import ValidationError

from users.models import User
from users.tokens import (
    TokenExpiredError,
    TokenInvalidError,
    make_email_verification_token,
    make_password_reset_token,
    verify_email_verification_token,
    verify_password_reset_token,
)
from users.services._email import send_email

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Login response
# ---------------------------------------------------------------------------

def build_client_login_response(user: User, tokens: dict) -> dict:
    """Assemble the JSON payload returned to the client on successful login."""
    profile         = getattr(user, "client_profile", None)
    onboarding_done = bool(profile and profile.onboarding_complete)

    return {
        **tokens,
        "user_id":         str(user.pk),
        "email":           user.email,
        "role":            user.role,
        "full_name":       user.full_name,
        "is_verified":     user.is_verified,
        "onboarding_done": onboarding_done,
    }


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

def verify_client_email(token: str) -> User:
    """
    Decode the verification token, mark the client as verified, and send
    the confirmation email.

    Idempotent — if the user is already verified, returns immediately
    without re-sending the confirmation email.

    Raises
    ------
    TokenExpiredError  — token is valid but past the 3-day window.
    TokenInvalidError  — bad signature, tampered, or user not found.

    Returns
    -------
    User — the verified user instance.
    """
    user = verify_email_verification_token(token)  # raises on bad/expired token

    if user.role != "client":
        logger.warning(
            "verify_client_email called with a non-client token for user %s (role=%s).",
            user.pk, user.role,
        )
        raise TokenInvalidError("This verification link is not valid for a client account.")

    if user.is_verified:
        logger.debug("verify_client_email: user %s already verified — no-op.", user.pk)
        return user

    user.is_verified = True
    user.save(update_fields=["is_verified"])
    logger.info("Client %s email verified.", user.pk)

    send_client_verification_confirmation(user)
    return user


def send_client_verification_confirmation(user: User) -> None:
    """
    Send a "your email is now verified" confirmation email to the client.

    Called either by verify_client_email() above, or directly by
    EmailVerificationView when the view handles token decoding itself.
    Does NOT decode the token — single decode is the contract.
    """
    send_email(
        subject  = "Your Emovia email is verified",
        template = "users/emails/email_verified.html",
        context  = {"user": user},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Resend verification email
# ---------------------------------------------------------------------------

def resend_client_verification_email(email: str) -> None:
    """
    Resend a fresh verification link.

    Always returns without error — never reveals whether the email exists
    (anti-enumeration).

    Filters: active=True, deleted_at=None, role=client, is_verified=False.
    Silent no-op if:
      - email not found
      - account is already verified
      - account is deleted or inactive
    """
    try:
        user = User.objects.get(
            email              = email,
            is_active          = True,
            deleted_at__isnull = True,
            role               = "client",
        )
    except User.DoesNotExist:
        logger.debug("resend_client_verification_email: no active client found for %s.", email)
        return

    if user.is_verified:
        logger.debug("resend_client_verification_email: user %s already verified.", user.pk)
        return

    token = make_email_verification_token(user)
    link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
    send_email(
        subject  = "Your Emovia verification link",
        template = "users/emails/verify_email.html",
        context  = {"user": user, "verification_link": link},
        to       = user.email,
    )
    logger.info("Verification email resent to client %s.", user.pk)


# ---------------------------------------------------------------------------
# Password change (authenticated)
# ---------------------------------------------------------------------------

def change_client_password(user: User, current_password: str, new_password: str) -> None:
    """
    Verify the current password then set the new one.

    Raises
    ------
    ValidationError — wrong current password, or social account with no
                      usable password.

    Sends a notification email after a successful change.
    """
    if user.is_social_account and not user.has_usable_password():
        raise ValidationError({
            "current_password": (
                f"This account was created via "
                f"{user.social_provider or 'social login'} and has no password to change."
            )
        })

    if not user.check_password(current_password):
        raise ValidationError({"current_password": "Current password is incorrect."})

    user.set_password(new_password)
    user.save(update_fields=["password"])
    logger.info("Client %s changed their password.", user.pk)

    send_email(
        subject  = "Your Emovia password has been changed",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Password reset (unauthenticated two-step flow)
# ---------------------------------------------------------------------------

def request_client_password_reset(email: str) -> None:
    """
    Step 1 — always returns without error (anti-enumeration).

    Handles edge cases:
      - Unknown / deleted / inactive email  → silent no-op
      - Social account with no password     → sends a "not available" email
        so the user understands why they got no reset link

    Filters deleted_at__isnull=True to avoid emailing anonymised addresses.
    """
    try:
        user = User.objects.get(
            email              = email,
            is_active          = True,
            deleted_at__isnull = True,
            role               = "client",
        )
    except User.DoesNotExist:
        logger.debug("request_client_password_reset: no active client found for %s.", email)
        return

    if user.is_social_account and not user.has_usable_password():
        send_email(
            subject  = "Emovia — password reset not available",
            template = "users/emails/social_account_no_password.html",
            context  = {"user": user},
            to       = user.email,
        )
        logger.info(
            "Password reset requested for social-auth client %s — notified, no link sent.",
            user.pk,
        )
        return

    token = make_password_reset_token(user)
    link  = f"{settings.FRONTEND_BASE_URL}/reset-password?token={token}"
    send_email(
        subject  = "Reset your Emovia password",
        template = "users/emails/password_reset.html",
        context  = {"user": user, "reset_link": link, "expiry_hours": 2},
        to       = user.email,
    )
    logger.info("Password reset email sent to client %s.", user.pk)


def confirm_client_password_reset(user: User, new_password: str) -> None:
    """
    Step 2 — receive the already-decoded User and set the new password.

    The token was decoded ONCE by PasswordResetConfirmView, which detected
    the role and dispatched here. We do NOT re-decode — no double-decode race.

    After set_password the token is automatically invalidated because
    Django's default_token_generator checks the password hash, so a second
    attempt with the same link correctly yields TokenInvalidError.
    """
    user.set_password(new_password)
    user.save(update_fields=["password"])
    logger.info("Client %s completed a password reset.", user.pk)

    send_email(
        subject  = "Your Emovia password has been reset",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )