"""
users/serializers/__init__.py

Single import surface for all serializers.
Views import from here — never from the sub-modules directly.

auth.py is the canonical source for all auth serializers.
login.py has been removed; its content has been merged into auth.py.
"""
from users.serializers.auth import (
    LoginSerializer,
    LoginResponseSerializer,
    EmailVerificationSerializer,
    ResendVerificationSerializer,
    PasswordChangeSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
)
from users.serializers.client_registration import ClientRegistrationSerializer
from users.serializers.peer_registration import PeerApplicationSerializer
from users.serializers.profile import (
    UserSummarySerializer,
    ClientProfileSerializer,
    ClientProfileUpdateSerializer,
    PeerProfileSerializer,
    PeerProfileUpdateSerializer,
    PeerPublicCardSerializer,
)
from users.serializers.social import SocialAuthSerializer, SocialAuthResponseSerializer

__all__ = [
    # Auth
    "LoginSerializer",
    "LoginResponseSerializer",
    "EmailVerificationSerializer",
    "ResendVerificationSerializer",
    "PasswordChangeSerializer",
    "PasswordResetRequestSerializer",
    "PasswordResetConfirmSerializer",
    # Registration
    "ClientRegistrationSerializer",
    "PeerApplicationSerializer",
    # Profile
    "UserSummarySerializer",
    "ClientProfileSerializer",
    "ClientProfileUpdateSerializer",
    "PeerProfileSerializer",
    "PeerProfileUpdateSerializer",
    "PeerPublicCardSerializer",
    # Social
    "SocialAuthSerializer",
    "SocialAuthResponseSerializer",
]