"""
users/permissions.py

All custom DRF permissions for the Emovia platform.

Design principles:
  - Each permission class has a single, clear responsibility.
  - Permissions compose naturally (use & / | in views).
  - Every class carries a message so the client always knows WHY it was denied.
  - Never leak existence of resources: unauthenticated gets 401, authenticated
    but unauthorised gets 403, non-owner gets 403 (not 404 for profile endpoints).
"""
from __future__ import annotations

from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.views import APIView

from users.models import UserRole, PeerStatus


# ---------------------------------------------------------------------------
# Authentication guard
# ---------------------------------------------------------------------------

class IsActiveUser(IsAuthenticated):
    """
    Extends IsAuthenticated: also rejects soft-deleted or deactivated accounts
    even if a valid JWT is still presented.
    """
    message = "Your account is inactive or has been removed."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        user = request.user
        return bool(user.is_active and not user.is_deleted)


# ---------------------------------------------------------------------------
# Role guards
# ---------------------------------------------------------------------------

class IsClient(IsActiveUser):
    """Only CLIENT role users."""
    message = "Only clients can perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.is_client


class IsPeer(IsActiveUser):
    """Only PEER role users (any pipeline stage)."""
    message = "Only peer supporters can perform this action."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.is_peer


class IsVerifiedPeer(IsPeer):
    """Peer with confirmed email AND active pipeline status."""
    message = (
        "Your account must be verified and active before you can perform this action. "
        "Please check your inbox for the verification email."
    )

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        user = request.user
        if not user.is_verified:
            return False
        profile = getattr(user, "peer_profile", None)
        return bool(profile and profile.status == PeerStatus.ACTIVE)


class IsAdminUser(IsActiveUser):
    """Staff / admin role only."""
    message = "Admin access required."

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.is_admin_user


class IsClientOrAdmin(IsActiveUser):
    """Client OR admin — e.g. admin can read any client profile."""
    message = "Clients or admins only."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        return request.user.is_client or request.user.is_admin_user


class IsPeerOrAdmin(IsActiveUser):
    """Peer OR admin."""
    message = "Peer supporters or admins only."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        return request.user.is_peer or request.user.is_admin_user


# ---------------------------------------------------------------------------
# Email verification guard
# ---------------------------------------------------------------------------

class IsEmailVerified(IsActiveUser):
    """
    Blocks access until the user has verified their email.
    For peers: enforced on all session-related endpoints.
    For clients: soft — they can use the platform but are nudged.
    """
    message = (
        "Please verify your email address before accessing this feature. "
        "Check your inbox or request a new verification email."
    )

    def has_permission(self, request: Request, view: APIView) -> bool:
        return super().has_permission(request, view) and request.user.is_verified


# ---------------------------------------------------------------------------
# Object-level ownership
# ---------------------------------------------------------------------------

class IsProfileOwner(IsActiveUser):
    """
    Object-level: the requesting user may only touch their OWN profile.
    Works for both ClientProfile and PeerProfile because both have a
    `.user_id` field.

    Usage:
        permission_classes = [IsProfileOwner]
        # In the view: get_object() must return the profile instance.
    """
    message = "You can only view or edit your own profile."

    def has_object_permission(
        self, request: Request, view: APIView, obj
    ) -> bool:
        # obj is ClientProfile or PeerProfile
        owner_id = getattr(obj, "user_id", None) or getattr(obj, "pk", None)
        return str(owner_id) == str(request.user.pk)


class IsOwnerOrAdmin(IsActiveUser):
    """
    Object-level: owner OR admin staff can access.
    Admins can read/write any profile for moderation purposes.
    """
    message = "You do not have permission to access this resource."

    def has_object_permission(
        self, request: Request, view: APIView, obj
    ) -> bool:
        if request.user.is_admin_user:
            return True
        owner_id = getattr(obj, "user_id", None) or getattr(obj, "pk", None)
        return str(owner_id) == str(request.user.pk)


# ---------------------------------------------------------------------------
# Peer-specific capability gates
# ---------------------------------------------------------------------------

class CanAcceptSessions(IsVerifiedPeer):
    """
    Peer is verified, active, and has not exceeded their weekly session cap.
    Used on session-request accept endpoints.
    """
    message = "You are not currently eligible to accept sessions."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        profile = getattr(request.user, "peer_profile", None)
        if not profile:
            return False
        # Let the service layer decide if the cap is reached;
        # here we just confirm the peer is structurally eligible.
        return profile.is_active_peer


class CanToggleAvailability(IsVerifiedPeer):
    """
    Only active peers can flip their is_available_now flag.
    Suspended or retired peers cannot mark themselves available.
    """
    message = "Only active peer supporters can change their availability."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        profile = getattr(request.user, "peer_profile", None)
        return bool(profile and profile.status == PeerStatus.ACTIVE)


# ---------------------------------------------------------------------------
# Client-specific gates
# ---------------------------------------------------------------------------

class HasCompletedOnboarding(IsActiveUser):
    """
    User (client or peer) has finished the onboarding flow.
    Required before booking / accepting sessions.
    """
    message = "Please complete your onboarding before using this feature."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        profile = request.user.get_profile()
        return bool(profile and profile.onboarding_complete)


class HasAcceptedTerms(IsActiveUser):
    """
    User has accepted Terms of Service and Privacy Policy.
    Guards any data-processing endpoint.
    """
    message = "You must accept the Terms of Service and Privacy Policy to continue."

    def has_permission(self, request: Request, view: APIView) -> bool:
        if not super().has_permission(request, view):
            return False
        profile = request.user.get_profile()
        if not profile:
            return False
        return bool(
            getattr(profile, "terms_accepted_at", None)
            and getattr(profile, "privacy_accepted_at", None)
        )


# ---------------------------------------------------------------------------
# Read-only variant helpers
# ---------------------------------------------------------------------------

class IsOwnerReadOnly(IsProfileOwner):
    """
    Owner gets full access; everyone else (incl. other authenticated users)
    gets 403. Use when you want to allow GET but block PATCH/DELETE for
    non-owners even if they somehow reach the view.

    NOTE: This is deliberately strict — combine with IsOwnerOrAdmin when
    admins need write access too.
    """
    SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

    def has_object_permission(
        self, request: Request, view: APIView, obj
    ) -> bool:
        if request.method in self.SAFE_METHODS:
            # Safe methods: must still be the owner (no peeking at others)
            return super().has_object_permission(request, view, obj)
        # Mutations: must be owner
        return super().has_object_permission(request, view, obj)