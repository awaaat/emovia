"""
users/serializers/social.py

Social (OAuth2) authentication serializers.
Frontend completes the OAuth flow and sends the provider token here.
We validate it server-side and return JWT tokens.
"""
from rest_framework import serializers
from users.models import UserRole


SUPPORTED_PROVIDERS = ("google", "linkedin", "facebook", "apple")


class SocialAuthSerializer(serializers.Serializer):
    """
    Body sent by the frontend after completing an OAuth redirect / pop-up.

    provider      — identity provider slug, e.g. "google"
    access_token  — OAuth2 access token (all providers except Apple)
    id_token      — OIDC id_token (Apple requires this instead of access_token)
    role          — role to assign if this is a NEW account (ignored for existing)
    """
    provider     = serializers.ChoiceField(choices=SUPPORTED_PROVIDERS)
    access_token = serializers.CharField(required=False, allow_blank=True)
    id_token     = serializers.CharField(required=False, allow_blank=True)
    role         = serializers.ChoiceField(
        choices=[UserRole.CLIENT, UserRole.PEER],
        default=UserRole.CLIENT,
    )

    def validate(self, attrs: dict) -> dict:
        provider = attrs["provider"]
        if provider == "apple":
            if not attrs.get("id_token"):
                raise serializers.ValidationError(
                    {"id_token": "Apple sign-in requires an id_token."}
                )
        else:
            if not attrs.get("access_token"):
                raise serializers.ValidationError(
                    {"access_token": f"{provider} sign-in requires an access_token."}
                )
        return attrs


class SocialAuthResponseSerializer(serializers.Serializer):
    """Documents the shape returned after successful social auth."""
    access          = serializers.CharField()
    refresh         = serializers.CharField()
    user_id         = serializers.UUIDField()
    email           = serializers.EmailField()
    role            = serializers.CharField()
    is_new_account  = serializers.BooleanField()
    onboarding_done = serializers.BooleanField()