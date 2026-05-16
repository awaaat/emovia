"""
users/serializers/login.py

Login (email + password) and token-refresh serializers.
Returns access + refresh JWT tokens alongside a slim user payload
so the frontend doesn't need a second /me call on login.
"""
from django.contrib.auth import authenticate
from django.utils import timezone
from rest_framework import serializers

from users.models import User, UserRole
from users.tokens import generate_tokens_for_user


class LoginSerializer(serializers.Serializer):
    email    = serializers.EmailField()
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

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
                "No account found with these credentials."
            )

        if not user.is_active:
            raise serializers.ValidationError(
                "This account has been deactivated. Please contact support."
            )

        if user.is_deleted:
            raise serializers.ValidationError(
                "This account no longer exists."
            )

        # Stamp last login
        user.last_login = timezone.now()
        user.save(update_fields=["last_login"])

        tokens = generate_tokens_for_user(user)

        attrs["user"]   = user
        attrs["tokens"] = tokens
        return attrs


class LoginResponseSerializer(serializers.Serializer):
    """
    Shape of the JSON returned on successful login.
    Used only for Swagger documentation — not for validation.
    """
    access          = serializers.CharField()
    refresh         = serializers.CharField()
    user_id         = serializers.UUIDField()
    email           = serializers.EmailField()
    role            = serializers.ChoiceField(choices=UserRole.choices)
    full_name       = serializers.CharField()
    is_verified     = serializers.BooleanField()
    onboarding_done = serializers.BooleanField()


class EmailVerificationSerializer(serializers.Serializer):
    """Validates the signed token from the verification email."""
    token = serializers.CharField()


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )
    new_password     = serializers.CharField(
        write_only=True, min_length=8, style={"input_type": "password"}
    )
    confirm_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()

    def validate_email(self, value: str) -> str:
        return value.lower().strip()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token            = serializers.CharField()
    new_password     = serializers.CharField(
        write_only=True, min_length=8, style={"input_type": "password"}
    )
    confirm_password = serializers.CharField(
        write_only=True, style={"input_type": "password"}
    )

    def validate(self, attrs: dict) -> dict:
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs