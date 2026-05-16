"""
gamification/urls.py

URL configuration for the gamification app.

All endpoints are under /api/gamification/ (mounted in core/urls.py).
"""

from django.urls import path

from .views import (
    GamificationSummaryView,
    UserLevelView,
    UserBadgesView,
    EarnedBadgesView,
    UserStreaksView,
    UserMilestonesView,
    XPHistoryView,
    LeaderboardView,
    AdminBadgeCatalogueView,
    AdminAwardBadgeView,
)

app_name = "gamification"

urlpatterns = [
    # User-facing endpoints
    path("summary/", GamificationSummaryView.as_view(), name="summary"),
    path("level/", UserLevelView.as_view(), name="level"),
    path("badges/", UserBadgesView.as_view(), name="badges"),
    path("badges/earned/", EarnedBadgesView.as_view(), name="earned-badges"),
    path("streaks/", UserStreaksView.as_view(), name="streaks"),
    path("milestones/", UserMilestonesView.as_view(), name="milestones"),
    path("xp/history/", XPHistoryView.as_view(), name="xp-history"),
    path("leaderboard/", LeaderboardView.as_view(), name="leaderboard"),

    # Admin endpoints
    path("admin/badges/", AdminBadgeCatalogueView.as_view(), name="admin-badge-catalogue"),
    path(
        "admin/badges/<str:badge_key>/award/<uuid:user_id>/",
        AdminAwardBadgeView.as_view(),
        name="admin-award-badge",
    ),
]