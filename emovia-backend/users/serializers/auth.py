"""
users/serializers/auth.py

Canonical authentication serializers.  login.py has been removed;
this is the single source of truth for all auth-related serializers.

Fixes applied vs the original split files:
  - PasswordChangeSerializer: uses confirm_new_password (consistent with
    the service layer which reads validated_data["new_password"]).
  - LoginSerializer: social-account bypass check is present (was missing
    in the login.py variant).
  - ResendVerificationSerializer: added here (was only in auth.py).
  - All field names are consistent across the codebase.
"""
from __future__ import annotations

from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework import serializers

from users.models import User, UserRole
from users.tokens import generate_tokens_for_user


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------

class LoginSerializer(serializers.Serializer):
    email    = serializers.EmailField()
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    def validate(self, attrs: dict) -> dict:
        email    = attrs["email"].lower().strip()
        password = attrs["password"]

        if not email or not password:
            raise serializers.ValidationError("Email and password are required.")

        user: User | None = authenticate(
            request=self.context.get("request"),
            username=email,
            password=password,
        )

        if user is None:
            raise serializers.ValidationError(
                "No active account found with the given credentials.",
                code="authentication_failed",
            )

        if not user.is_active:
            raise serializers.ValidationError(
                "This account has been deactivated. Please contact support.",
                code="account_disabled",
            )

        if user.is_deleted:
            raise serializers.ValidationError(
                "This account no longer exists.",
                code="account_deleted",
            )

        # Social accounts may have no usable password — prevent silent bypass.
        if user.is_social_account and not user.has_usable_password():
            raise serializers.ValidationError(
                f"This account was created via "
                f"{user.social_provider or 'social login'}. "
                "Please use that sign-in method.",
                code="social_account",
            )

        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])

        attrs["user"]   = user
        attrs["tokens"] = generate_tokens_for_user(user)
        return attrs


class LoginResponseSerializer(serializers.Serializer):
    """Documents the login success response shape. Read-only / Swagger use."""
    access          = serializers.CharField()
    refresh         = serializers.CharField()
    user_id         = serializers.UUIDField()
    email           = serializers.EmailField()
    role            = serializers.ChoiceField(choices=UserRole.choices)
    full_name       = serializers.CharField()
    is_verified     = serializers.BooleanField()
    onboarding_done = serializers.BooleanField()


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

class EmailVerificationSerializer(serializers.Serializer):
    """Body: { token: '<signed token from email link>' }"""
    token = serializers.CharField()


class ResendVerificationSerializer(serializers.Serializer):
    """
    Request a fresh verification email.
    Only requires the email so unauthenticated users can retry.
    """
    email = serializers.EmailField()

    def validate_email(self, value: str) -> str:
        return value.lower().strip()


# ---------------------------------------------------------------------------
# Password change (authenticated user)
# ---------------------------------------------------------------------------

class PasswordChangeSerializer(serializers.Serializer):
    """
    Requires the current password to prevent session-hijack abuse.
    Field name 'confirm_new_password' is used consistently in the view
    and service layers.
    """
    current_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )
    new_password = serializers.CharField(
        write_only=True,
        min_length=8,
        style={"input_type": "password"},
    )
    confirm_new_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    def validate_new_password(self, value: str) -> str:
        from django.contrib.auth.password_validation import validate_password
        validate_password(value)
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["confirm_new_password"]:
            raise serializers.ValidationError(
                {"confirm_new_password": "Passwords do not match."}
            )
        return attrs


# ---------------------------------------------------------------------------
# Password reset (unauthenticated two-step flow)
# ---------------------------------------------------------------------------

class PasswordResetRequestSerializer(serializers.Serializer):
    """
    Step 1 — user submits their email.
    Always returns 200 (anti-enumeration).
    """
    email = serializers.EmailField()

    def validate_email(self, value: str) -> str:
        return value.lower().strip()


class PasswordResetConfirmSerializer(serializers.Serializer):
    """
    Step 2 — user submits the token from the email + new password.
    """
    token            = serializers.CharField()
    new_password     = serializers.CharField(
        write_only=True,
        min_length=8,
        style={"input_type": "password"},
    )
    confirm_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    def validate_new_password(self, value: str) -> str:
        from django.contrib.auth.password_validation import validate_password
        validate_password(value)
        return value

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs