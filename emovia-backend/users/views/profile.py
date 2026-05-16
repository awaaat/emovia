"""
users/views/profile.py

Profile endpoints (all require authentication):

  GET   /api/users/me/client/              — read own client profile
  PATCH /api/users/me/client/              — update own client profile
  GET   /api/users/me/peer/               — read own peer profile
  PATCH /api/users/me/peer/               — update own peer profile
  PATCH /api/users/me/peer/availability/  — toggle is_available_now
  GET   /api/users/peers/                 — public peer list for matching

Query parameters for GET /api/users/peers/:
  language    — ISO 639-1 code (e.g. ?language=sw)
  experience  — partial tag match (e.g. ?experience=anxiety)
  vent        — "true" to return only peers who accept vent sessions
  page / page_size

Security notes
--------------
  - PeerPublicListView filters to ACTIVE + verified + is_available_now.
    Suspended, applied, training, and retired peers are never exposed.
  - All profile views use IsProfileOwner (object-level) in addition to
    role guards so a client cannot read a peer profile and vice versa.
  - PeerAvailabilityView uses CanToggleAvailability which enforces
    active pipeline status at the permission layer — not just in the
    serializer validator.
  - Pagination is applied to PeerPublicListView to prevent full-table
    exposure through a single request.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import ClientProfile, PeerProfile, PeerStatus
from users.permissions import (
    IsClient,
    IsPeer,
    IsOwnerOrAdmin,
    CanToggleAvailability,
)
from users.serializers import (
    ClientProfileSerializer,
    ClientProfileUpdateSerializer,
    PeerProfileSerializer,
    PeerProfileUpdateSerializer,
    PeerPublicCardSerializer,
)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class PeerListPagination(PageNumberPagination):
    page_size              = 20
    page_size_query_param  = "page_size"
    max_page_size          = 100


# ---------------------------------------------------------------------------
# Client profile
# ---------------------------------------------------------------------------

class ClientProfileView(APIView):
    """
    GET  /api/users/me/client/   — read own profile
    PATCH /api/users/me/client/  — update own profile

    Access: client role + is owner (IsClient enforces role; IsOwnerOrAdmin
    enforces ownership at object level).
    """
    permission_classes = [IsClient]

    def _get_profile(self, request: Request) -> ClientProfile:
        try:
            profile = request.user.client_profile
        except ClientProfile.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Client profile not found.")

        perm = IsOwnerOrAdmin()
        if not perm.has_object_permission(request, self, profile):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied(perm.message)

        return profile

    def get(self, request: Request) -> Response:
        profile    = self._get_profile(request)
        serializer = ClientProfileSerializer(profile)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request: Request) -> Response:
        profile    = self._get_profile(request)
        serializer = ClientProfileUpdateSerializer(
            profile,
            data    = request.data,
            partial = True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            ClientProfileSerializer(profile).data,
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Peer profile
# ---------------------------------------------------------------------------

class PeerProfileView(APIView):
    """
    GET   /api/users/me/peer/   — read own profile
    PATCH /api/users/me/peer/   — update own profile (bio, availability, etc.)

    Access: peer role + is owner.
    Read-only fields (status, ratings, training) are enforced by the
    serializer's read_only_fields list.
    """
    permission_classes = [IsPeer]

    def _get_profile(self, request: Request) -> PeerProfile:
        try:
            profile = request.user.peer_profile
        except PeerProfile.DoesNotExist:
            from rest_framework.exceptions import NotFound
            raise NotFound("Peer profile not found.")

        perm = IsOwnerOrAdmin()
        if not perm.has_object_permission(request, self, profile):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied(perm.message)

        return profile

    def get(self, request: Request) -> Response:
        profile    = self._get_profile(request)
        serializer = PeerProfileSerializer(profile)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request: Request) -> Response:
        profile    = self._get_profile(request)
        serializer = PeerProfileUpdateSerializer(
            profile,
            data    = request.data,
            partial = True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(
            PeerProfileSerializer(profile).data,
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Peer availability toggle
# ---------------------------------------------------------------------------

class PeerAvailabilityView(APIView):
    """
    PATCH /api/users/me/peer/availability/

    Body: { "is_available_now": true | false }

    Access: CanToggleAvailability — enforces peer role, email verification,
    AND active pipeline status at the permission layer.  Suspended, retired,
    training, and applied peers are blocked before the view logic runs.
    """
    permission_classes = [CanToggleAvailability]

    def patch(self, request: Request) -> Response:
        is_available = request.data.get("is_available_now")

        if not isinstance(is_available, bool):
            from rest_framework.exceptions import ValidationError
            raise ValidationError(
                {"is_available_now": "This field must be a boolean (true or false)."}
            )

        profile = request.user.peer_profile
        profile.is_available_now = is_available
        profile.save(update_fields=["is_available_now"])

        return Response(
            {
                "is_available_now": profile.is_available_now,
                "detail": (
                    "You are now available for sessions."
                    if is_available
                    else "You are now marked as unavailable."
                ),
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Public peer list (for client-facing matching UI)
# ---------------------------------------------------------------------------

class PeerPublicListView(APIView):
    """
    GET /api/users/peers/

    Returns the paginated list of active, available peers for the matching UI.

    Security filters (always applied):
      - status = ACTIVE
      - user.is_verified = True
      - is_available_now = True

    Optional query parameters:
      - language    : ISO 639-1 code (e.g. ?language=sw)
      - experience  : partial tag match (e.g. ?experience=anxiety)
      - vent        : "true" to filter to peers who accept vent sessions
      - page / page_size

    Vent sessions
    -------------
    When ?vent=true is passed, only peers with accepts_vent_sessions=True
    are returned. These peers have explicitly opted in to receiving
    unfiltered emotional expression from clients — including strong language,
    yelling, or venting frustration — so the client should be matched only
    with someone who has consented to that dynamic.
    """
    from users.permissions import IsActiveUser
    permission_classes = [IsActiveUser]

    pagination_class = PeerListPagination

    def get(self, request: Request) -> Response:
        qs = (
            PeerProfile.objects
            .filter(
                status                   = PeerStatus.ACTIVE,
                user__is_verified        = True,
                is_available_now         = True,
                user__is_active          = True,
                user__deleted_at__isnull = True,
            )
            .select_related("user")
            .order_by("-average_rating", "-total_sessions")
        )

        # Language filter
        language = request.query_params.get("language")
        if language:
            qs = qs.filter(language=language.strip().lower())

        # Experience tag filter
        experience = request.query_params.get("experience")
        if experience:
            # NOTE: full-table scan on pipe-separated field.
            # Migrate to M2M Tag model before peer list exceeds ~500 records.
            qs = qs.filter(experience_tags__icontains=experience.strip().lower())

        # Vent session filter — only include peers who have opted in
        vent = request.query_params.get("vent", "").strip().lower()
        if vent == "true":
            qs = qs.filter(accepts_vent_sessions=True)

        paginator = PeerListPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = PeerPublicCardSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = PeerPublicCardSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)