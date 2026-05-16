"""
users/serializers/registration_client.py

Client registration serializer.

Design principle: absolute minimum friction.
A client is someone reaching out for emotional support — we must not
put obstacles between them and the platform.

Fields collected at registration:
  - email         (unique, normalised)
  - password      (validated against Django's AUTH_PASSWORD_VALIDATORS)
  - terms + privacy acceptance (legal requirement, no skipping)

Everything else — name, timezone, topic tags, avatar — is collected
during the onboarding flow AFTER they are already logged in.
This is intentional: a person in distress will not fill a long form.
"""
from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from users.models import User, UserRole


class ClientRegistrationSerializer(serializers.Serializer):
    """
    Minimal client sign-up.
    Does NOT extend ModelSerializer — we control the field list explicitly
    so nothing from User bleeds in accidentally.
    """

    email = serializers.EmailField(
        help_text="Must be a valid, unique email address.",
    )
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        style={"input_type": "password"},
        help_text="Minimum 8 characters.",
    )
    confirm_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )
    terms_accepted = serializers.BooleanField(
        help_text="Must be true. User has read and accepts the Terms of Service.",
    )
    privacy_accepted = serializers.BooleanField(
        help_text="Must be true. User has read and accepts the Privacy Policy.",
    )

    # ------------------------------------------------------------------
    # Field-level validation
    # ------------------------------------------------------------------

    def validate_email(self, value: str) -> str:
        value = value.lower().strip()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "An account with this email address already exists."
            )
        return value

    def validate_password(self, value: str) -> str:
        # Runs MinimumLength, CommonPassword, NumericPassword validators
        validate_password(value)
        return value

    def validate_terms_accepted(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "You must accept the Terms of Service to create an account."
            )
        return value

    def validate_privacy_accepted(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "You must accept the Privacy Policy to create an account."
            )
        return value

    # ------------------------------------------------------------------
    # Cross-field validation
    # ------------------------------------------------------------------

    def validate(self, attrs: dict) -> dict:
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs

    # ------------------------------------------------------------------
    # Creation
    # ------------------------------------------------------------------

    def create(self, validated_data: dict) -> User:
        now              = timezone.now()
        terms_accepted   = validated_data["terms_accepted"]
        privacy_accepted = validated_data["privacy_accepted"]

        user = User.objects.create_user(
            email    = validated_data["email"],
            password = validated_data["password"],
            role     = UserRole.CLIENT,
            # Name deliberately left blank — filled during onboarding
        )

        # The ClientProfile is created by the post_save signal on User.
        # Stamp consent timestamps immediately.
        profile = user.client_profile
        if terms_accepted:
            profile.terms_accepted_at = now
        if privacy_accepted:
            profile.privacy_accepted_at = now
        profile.save(update_fields=["terms_accepted_at", "privacy_accepted_at"])

        return user