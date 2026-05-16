"""
users/services/peer_authentication.py

Authentication service for PEER accounts.

Mirrors client_authentication.py in structure but adds peer-specific
behaviour:

  - Login response includes pipeline status and training progress so the
    frontend can route immediately without a /me call.
  - Email verification confirmation message reflects vetting pipeline state
    (not "you're all set" but "your application is under review").
  - Password reset is disabled for peers in APPLIED / SCREENING state who
    haven't verified their email yet — they must verify first.
  - All User lookups filter deleted_at__isnull=True.

Changes vs the stub that was previously missing:
  - Fully implemented — was previously ImportError at startup.
"""
from __future__ import annotations

import logging

from django.conf import settings
from rest_framework.exceptions import ValidationError

from users.models import User, PeerStatus
from users.tokens import (
    make_email_verification_token,
    make_password_reset_token,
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
    status          = profile.status if profile else PeerStatus.APPLIED
    training_done   = bool(profile and profile.training_completed_at)

    return {
        **tokens,
        "user_id":         str(user.pk),
        "email":           user.email,
        "role":            user.role,
        "full_name":       user.full_name,
        "is_verified":     user.is_verified,
        "onboarding_done": onboarding_done,
        "status":          status,
        "training_done":   training_done,
    }


# ---------------------------------------------------------------------------
# Email verification — confirmation helper (called by the view post-verify)
# ---------------------------------------------------------------------------

def send_peer_verification_confirmation(user: User) -> None:
    """
    Send "email verified, application under review" confirmation to the peer.

    Called by EmailVerificationView AFTER it has:
      1. Decoded the token
      2. Checked idempotency
      3. Set user.is_verified = True and saved

    Does NOT re-decode the token.
    """
    profile = getattr(user, "peer_profile", None)
    send_email(
        subject  = "Email verified — your Emovia application is under review",
        template = "users/emails/peer_email_verified.html",
        context  = {
            "user":    user,
            "profile": profile,
        },
        to = user.email,
    )


# ---------------------------------------------------------------------------
# Resend verification email
# ---------------------------------------------------------------------------

def resend_peer_verification_email(email: str) -> None:
    """
    Resend a fresh verification link to a peer.
    Always returns without error — never reveals whether the email exists.

    Filters: active=True, deleted_at=None, role=peer, is_verified=False.
    """
    try:
        user = User.objects.get(
            email              = email,
            is_active          = True,
            deleted_at__isnull = True,
            role               = "peer",
        )
    except User.DoesNotExist:
        return

    if user.is_verified:
        return

    token = make_email_verification_token(user)
    link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
    send_email(
        subject  = "Verify your Emovia application email",
        template = "users/emails/verify_email.html",
        context  = {"user": user, "verification_link": link},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Password change (authenticated)
# ---------------------------------------------------------------------------

def change_peer_password(user: User, current_password: str, new_password: str) -> None:
    """
    Verify current password then set the new one.
    Raises ValidationError on wrong current password.

    Social-auth peers have no usable password — they cannot use this endpoint.
    This is checked at the view level via the serializer, but we guard here too.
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

    send_email(
        subject  = "Your Emovia password has been changed",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )


# ---------------------------------------------------------------------------
# Password reset (unauthenticated)
# ---------------------------------------------------------------------------

def request_peer_password_reset(email: str) -> None:
    """
    Step 1 — always returns without error (anti-enumeration).

    Extra rule: if the peer has not yet verified their email we send the
    verification link instead of a reset link.  Unverified peers cannot
    log in anyway so a reset link is useless to them.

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
        return

    if user.is_social_account and not user.has_usable_password():
        send_email(
            subject  = "Emovia — password reset not available",
            template = "users/emails/social_account_no_password.html",
            context  = {"user": user},
            to       = user.email,
        )
        return

    # Unverified peer: nudge to verify email first rather than reset password.
    if not user.is_verified:
        token = make_email_verification_token(user)
        link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
        send_email(
            subject  = "Please verify your email before resetting your password",
            template = "users/emails/peer_verify_before_reset.html",
            context  = {"user": user, "verification_link": link},
            to       = user.email,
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


def confirm_peer_password_reset(user: User, new_password: str) -> None:
    """
    Step 2 — receive the already-decoded User and set the new password.

    The token was decoded ONCE by PasswordResetConfirmView, which detected
    the role and dispatched here.  We do not re-decode.
    """
    user.set_password(new_password)
    user.save(update_fields=["password"])

    send_email(
        subject  = "Your Emovia password has been reset",
        template = "users/emails/password_changed.html",
        context  = {"user": user},
        to       = user.email,
    )

class PeerRegistrationService:

    @classmethod
    def register(cls, serializer) -> dict:
        user = serializer.save()
        cls._send_verification_email(user)
        cls._notify_staff(user)

        return {
            "user_id":     str(user.pk),
            "email":       user.email,
            "role":        user.role,
            "is_verified": user.is_verified,
            "message": (
                "Application received. Please verify your email address — "
                "our team will be in touch once vetting begins."
            ),
        }

    @staticmethod
    def _send_verification_email(user: User) -> None:
        token = make_email_verification_token(user)
        link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
        send_email(
            subject  = "Verify your Emovia application email",
            template = "users/emails/verify_email.html",
            context  = {"user": user, "verification_link": link},
            to       = user.email,
        )

    @staticmethod
    def _notify_staff(user: User) -> None:
        profile = getattr(user, "peer_profile", None)
        send_email(
            subject  = f"New peer application: {user.full_name}",
            template = "users/emails/peer_application_received.html",
            context  = {"user": user, "profile": profile},
            to       = settings.PEER_APPLICATIONS_EMAIL,
        )