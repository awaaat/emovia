"""
users/services/peer_authentication.py

Authentication service for PEER accounts.

Covers:
  - Post-login response assembly
  - verify_peer_email             (token decode + mark verified + confirmation email)
  - send_peer_verification_confirmation  (called by view post-verify when the
    view handles decoding itself)
  - Resend verification email
  - Password change (authenticated)
  - Password reset request + confirm (unauthenticated)

Peer-specific behaviour vs the client equivalent
-------------------------------------------------
  - Login response includes pipeline status and training progress so the
    frontend can route immediately without a /me call.
  - Email verification confirmation reflects vetting pipeline state —
    "your application is under review", not "you're all set".
  - Password reset for unverified peers sends a verification nudge instead
    of a reset link — an unverified peer cannot log in anyway.
  - All User lookups filter deleted_at__isnull=True.
"""
from __future__ import annotations

import logging

from django.conf import settings
from rest_framework.exceptions import ValidationError

from users.models import User, PeerStatus
from users.tokens import (
    TokenInvalidError,
    make_email_verification_token,
    make_password_reset_token,
    verify_email_verification_token,
)
from users.services._email import send_email

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Login response
# ---------------------------------------------------------------------------

def build_peer_login_response(user: User, tokens: dict) -> dict:
    """
    Assemble the JSON payload returned to the peer on successful login.

    Includes pipeline status and training progress so the frontend can
    render the correct waiting-room or dashboard screen without a /me call.
    """
    profile         = getattr(user, "peer_profile", None)
    onboarding_done = bool(profile and profile.onboarding_complete)
    peer_status     = profile.status if profile else PeerStatus.APPLIED
    training_done   = bool(profile and profile.training_completed_at)

    return {
        **tokens,
        "user_id":         str(user.pk),
        "email":           user.email,
        "role":            user.role,
        "full_name":       user.full_name,
        "is_verified":     user.is_verified,
        "onboarding_done": onboarding_done,
        "status":          peer_status,
        "training_done":   training_done,
    }


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

def verify_peer_email(token: str) -> User:
    """
    Decode the verification token, mark the peer as verified, and send
    the confirmation email.

    Idempotent — if the peer is already verified, returns immediately
    without re-sending the confirmation email.

    Raises
    ------
    TokenExpiredError  — token is valid but past the 3-day window.
    TokenInvalidError  — bad signature, tampered, user not found, or
                         token belongs to a non-peer account.

    Returns
    -------
    User — the verified user instance.
    """
    user = verify_email_verification_token(token)  # raises on bad/expired token

    if user.role != "peer":
        logger.warning(
            "verify_peer_email called with a non-peer token for user %s (role=%s).",
            user.pk, user.role,
        )
        raise TokenInvalidError("This verification link is not valid for a peer account.")

    if user.is_verified:
        logger.debug("verify_peer_email: user %s already verified — no-op.", user.pk)
        return user

    user.is_verified = True
    user.save(update_fields=["is_verified"])
    logger.info("Peer %s email verified.", user.pk)

    send_peer_verification_confirmation(user)
    return user


def send_peer_verification_confirmation(user: User) -> None:
    """
    Send "email verified, application under review" confirmation to the peer.

    Called either by verify_peer_email() above, or directly by
    EmailVerificationView when the view handles token decoding itself.
    Does NOT decode the token — single decode is the contract.
    """
    profile = getattr(user, "peer_profile", None)
    send_email(
        subject  = "Email verified — your Emovia application is under review",
        template = "users/emails/peer_email_verified.html",
        context  = {"user": user, "profile": profile},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Resend verification email
# ---------------------------------------------------------------------------

def resend_peer_verification_email(email: str) -> None:
    """
    Resend a fresh verification link to a peer.

    Always returns without error — never reveals whether the email exists
    (anti-enumeration).

    Filters: active=True, deleted_at=None, role=peer, is_verified=False.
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
            role               = "peer",
        )
    except User.DoesNotExist:
        logger.debug("resend_peer_verification_email: no active peer found for %s.", email)
        return

    if user.is_verified:
        logger.debug("resend_peer_verification_email: peer %s already verified.", user.pk)
        return

    token = make_email_verification_token(user)
    link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
    send_email(
        subject  = "Verify your Emovia application email",
        template = "users/emails/verify_email.html",
        context  = {"user": user, "verification_link": link},
        to       = user.email,
    )
    logger.info("Verification email resent to peer %s.", user.pk)


# ---------------------------------------------------------------------------
# Password change (authenticated)
# ---------------------------------------------------------------------------

def change_peer_password(user: User, current_password: str, new_password: str) -> None:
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
    logger.info("Peer %s changed their password.", user.pk)

    send_email(
        subject  = "Your Emovia password has been changed",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Password reset (unauthenticated two-step flow)
# ---------------------------------------------------------------------------

def request_peer_password_reset(email: str) -> None:
    """
    Step 1 — always returns without error (anti-enumeration).

    Handles edge cases:
      - Unknown / deleted / inactive email  → silent no-op
      - Social account with no password     → sends "not available" email
      - Unverified peer                     → sends verification nudge instead
        of a reset link; an unverified peer cannot log in so a reset link
        would be useless and potentially confusing

    Filters deleted_at__isnull=True to avoid emailing anonymised addresses.
    """
    try:
        user = User.objects.get(
            email              = email,
            is_active          = True,
            deleted_at__isnull = True,
            role               = "peer",
        )
    except User.DoesNotExist:
        logger.debug("request_peer_password_reset: no active peer found for %s.", email)
        return

    if user.is_social_account and not user.has_usable_password():
        send_email(
            subject  = "Emovia — password reset not available",
            template = "users/emails/social_account_no_password.html",
            context  = {"user": user},
            to       = user.email,
        )
        logger.info(
            "Password reset requested for social-auth peer %s — notified, no link sent.",
            user.pk,
        )
        return

    if not user.is_verified:
        token = make_email_verification_token(user)
        link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
        send_email(
            subject  = "Please verify your email before resetting your password",
            template = "users/emails/peer_verify_before_reset.html",
            context  = {"user": user, "verification_link": link},
            to       = user.email,
        )
        logger.info(
            "Password reset requested for unverified peer %s — verification nudge sent.",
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
    logger.info("Password reset email sent to peer %s.", user.pk)


def confirm_peer_password_reset(user: User, new_password: str) -> None:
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
    logger.info("Peer %s completed a password reset.", user.pk)

    send_email(
        subject  = "Your Emovia password has been reset",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )