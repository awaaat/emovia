"""
gamification/views/views.py

Gamification REST API — user-facing endpoints.

Unlike analytics, gamification data IS exposed to end users.
All endpoints return ONLY the requesting user's own data — no cross-user
gamification data is ever returned.

Endpoints
---------
  GET  /api/gamification/summary/             — full gamification profile page
  GET  /api/gamification/level/               — lightweight level + XP (for header)
  GET  /api/gamification/badges/              — earned badges + available catalogue
  GET  /api/gamification/badges/earned/       — earned badges only (paginated)
  GET  /api/gamification/streaks/             — all streaks
  GET  /api/gamification/milestones/          — reached + pending milestones
  GET  /api/gamification/xp/history/          — paginated XP event log
  GET  /api/gamification/leaderboard/         — intentionally returns "not available"

  Admin-only:
  GET  /api/gamification/admin/badges/        — full badge catalogue management
  POST /api/gamification/admin/badges/<key>/award/<user_id>/  — manually award badge

Security
--------
  All user-facing endpoints: IsActiveUser.
  Admin endpoints: IsAdminUser.
  Users can only see their own gamification data — no user_id parameter
  on user-facing endpoints (always reads from request.user).

Pagination
----------
  Badges and XP history use PageNumberPagination.
  Default page size: 20. Max: 100.
"""
from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsActiveUser, IsAdminUser
from gamification.serializers import (
    BadgeDefinitionSerializer,
    UserBadgeSerializer,
    UserMilestoneSerializer,
    UserStreakSerializer,
    XPEventSerializer,
    UserLevelSerializer,
    GamificationSummarySerializer,
)
from gamification.services import (
    get_user_gamification_summary,
    get_user_level,
    get_user_badges,
    get_user_streaks,
    get_leaderboard,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class GamificationPagination(PageNumberPagination):
    page_size              = 20
    page_size_query_param  = "page_size"
    max_page_size          = 100


# ---------------------------------------------------------------------------
# User-facing views
# ---------------------------------------------------------------------------

class GamificationSummaryView(APIView):
    """
    GET /api/gamification/summary/

    Full gamification profile page payload.
    Returns level, all earned badges, streaks, milestones, and recent XP log.
    Expensive — intended for profile page load, not polling.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        data = get_user_gamification_summary(request.user)
        if not data:
            return Response(
                {"error": True, "code": "unavailable", "detail": "Gamification data unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(data, status=status.HTTP_200_OK)


class UserLevelView(APIView):
    """
    GET /api/gamification/level/

    Lightweight level + XP summary for navbar badge / header display.
    Cheap — reads from the UserLevel cache table, not raw XPEvents.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import UserLevel

        try:
            ul = UserLevel.objects.get(user=request.user)
            serializer = UserLevelSerializer(ul)
            return Response(serializer.data, status=status.HTTP_200_OK)
        except UserLevel.DoesNotExist:
            # User has no XP yet — return zero state
            return Response(
                {
                    "total_xp":       0,
                    "current_level":  0,
                    "level_name":     "Newcomer",
                    "xp_to_next":     100,
                    "level_progress": 0.0,
                    "leveled_up_at":  None,
                },
                status=status.HTTP_200_OK,
            )


class UserBadgesView(APIView):
    """
    GET /api/gamification/badges/

    Returns:
      - earned: list of earned UserBadge instances
      - available: list of BadgeDefinition entries not yet earned
                   (excludes hidden badges until earned)

    Query params:
      category — filter by BadgeCategory value
      rarity   — filter by BadgeRarity value
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import BadgeDefinition, UserBadge, BadgeRole

        # Earned badges
        earned_qs = (
            UserBadge.objects
            .filter(user=request.user)
            .select_related("badge")
            .order_by("-awarded_at")
        )

        # Optional filters
        category = request.query_params.get("category")
        if category:
            earned_qs = earned_qs.filter(badge__category=category)

        rarity = request.query_params.get("rarity")
        if rarity:
            earned_qs = earned_qs.filter(badge__rarity=rarity)

        earned = UserBadgeSerializer(earned_qs, many=True).data
        earned_badge_ids = {b["badge_key"] for b in earned}

        # Available (not earned, not hidden)
        role_filter = [BadgeRole.ANY]
        if request.user.role in ("peer", "client"):
            role_filter.append(request.user.role)

        available_qs = (
            BadgeDefinition.objects
            .filter(is_active=True, is_hidden=False, role__in=role_filter)
            .exclude(badge_key__in=earned_badge_ids)
            .order_by("category", "sort_order")
        )
        if category:
            available_qs = available_qs.filter(category=category)
        if rarity:
            available_qs = available_qs.filter(rarity=rarity)

        available = BadgeDefinitionSerializer(available_qs, many=True).data

        return Response(
            {
                "earned":       earned,
                "earned_count": len(earned),
                "available":    available,
            },
            status=status.HTTP_200_OK,
        )


class EarnedBadgesView(APIView):
    """
    GET /api/gamification/badges/earned/

    Paginated list of earned badges (newest first).
    Use this for the "your badges" collection page with infinite scroll.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import UserBadge

        qs = (
            UserBadge.objects
            .filter(user=request.user)
            .select_related("badge")
            .order_by("-awarded_at")
        )

        paginator = GamificationPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = UserBadgeSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = UserBadgeSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class UserStreaksView(APIView):
    """
    GET /api/gamification/streaks/

    Returns all streak records for the requesting user.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import UserStreak

        streaks = UserStreak.objects.filter(user=request.user).order_by("streak_type")
        serializer = UserStreakSerializer(streaks, many=True)
        return Response({"streaks": serializer.data}, status=status.HTTP_200_OK)


class UserMilestonesView(APIView):
    """
    GET /api/gamification/milestones/

    Returns:
      - reached: milestones the user has hit
      - pending: milestones not yet reached (for the "upcoming goals" panel)
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import UserMilestone, MilestoneDefinition, BadgeRole

        reached_qs = (
            UserMilestone.objects
            .filter(user=request.user)
            .select_related("milestone")
            .order_by("-reached_at")
        )
        reached = UserMilestoneSerializer(reached_qs, many=True).data
        reached_keys = {rm["milestone_key"] for rm in reached}

        role_filter = [BadgeRole.ANY]
        if request.user.role in ("peer", "client"):
            role_filter.append(request.user.role)

        from gamification.serializers import MilestoneDefinitionSerializer
        pending_qs = (
            MilestoneDefinition.objects
            .filter(is_active=True, role__in=role_filter)
            .exclude(milestone_key__in=reached_keys)
            .order_by("milestone_type", "threshold_value")
        )
        pending = MilestoneDefinitionSerializer(pending_qs, many=True).data

        return Response(
            {"reached": reached, "pending": pending},
            status=status.HTTP_200_OK,
        )


class XPHistoryView(APIView):
    """
    GET /api/gamification/xp/history/

    Paginated XP event log for the requesting user (newest first).
    Used by the "your XP history" panel on the profile page.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        from gamification.models import XPEvent

        qs = XPEvent.objects.filter(user=request.user).order_by("-occurred_at")

        paginator = GamificationPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = XPEventSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = XPEventSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class LeaderboardView(APIView):
    """
    GET /api/gamification/leaderboard/

    Intentionally disabled. See get_leaderboard() in query_service.py for
    the design rationale.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        return Response(get_leaderboard(), status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Admin views
# ---------------------------------------------------------------------------

class AdminBadgeCatalogueView(APIView):
    """
    GET  /api/gamification/admin/badges/     — list all badges (incl. hidden)
    """
    permission_classes = [IsAdminUser]

    def get(self, request: Request) -> Response:
        from gamification.models import BadgeDefinition

        qs = BadgeDefinition.objects.all().order_by("category", "sort_order")

        # Include hidden badges for admins
        category = request.query_params.get("category")
        if category:
            qs = qs.filter(category=category)

        serializer = BadgeDefinitionSerializer(qs, many=True)
        return Response({"badges": serializer.data, "count": qs.count()}, status=status.HTTP_200_OK)


class AdminAwardBadgeView(APIView):
    """
    POST /api/gamification/admin/badges/<badge_key>/award/<user_id>/

    Manually award a badge to a user (e.g. for exceptional contribution).
    """
    permission_classes = [IsAdminUser]

    def post(self, request: Request, badge_key: str, user_id: str) -> Response:
        from django.contrib.auth import get_user_model
        from gamification.services.award_service import _award_badge

        User = get_user_model()

        try:
            recipient = User.objects.get(pk=user_id, is_active=True, deleted_at__isnull=True)
        except (User.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "User not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        user_badge = _award_badge(
            user       = recipient,
            badge_key  = badge_key,
            awarded_by = request.user,
        )

        if user_badge is None:
            return Response(
                {
                    "error":  True,
                    "code":   "already_awarded_or_not_found",
                    "detail": (
                        f"Badge '{badge_key}' was either already awarded to this user "
                        "or does not exist."
                    ),
                },
                status=status.HTTP_409_CONFLICT,
            )

        return Response(
            {
                "detail":     f"Badge '{badge_key}' awarded to {recipient.email}.",
                "badge_key":  badge_key,
                "user_id":    str(recipient.pk),
                "awarded_at": user_badge.awarded_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )