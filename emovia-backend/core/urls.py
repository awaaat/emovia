"""
core/urls.py

Central URL configuration for the Emovia platform.

Mount points
------------
  /api/users/          → users app     (auth, registration, profiles)
  /api/matching/       → matching app  (match requests, session lifecycle)
  /api/sessions/       → matching app  (session list, join, feedback)
  /api/rooms/          → rooms app     (room detail, messages, media, calls)
  /api/notifications/  → notifications app (inbox, preferences, push tokens)
  /api/triage/         → triage app    (assessments, safety plans, pathways, etc.)
  /api/journal/        → journal app   (entries, prompts, mood logs)
  /api/gamification/   → gamification app
  /api/analytics/      → analytics app
  /api/resources/      → resources app (self‑help articles, videos, crisis info)

WebSocket URL patterns are registered in core/asgi.py — NOT here.
  ws://.../ws/rooms/<room_id>/     → rooms.consumers.ChatConsumer
  ws://.../ws/notifications/       → notifications.consumers.NotificationConsumer
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from matching.urls import session_urlpatterns


urlpatterns = [
    path("admin/", admin.site.urls),

    # Users — auth, registration, profiles
    path("api/users/", include("users.urls", namespace="users")),

    # Matching — request, accept, status
    path("api/matching/", include("matching.urls", namespace="matching")),

    # Sessions — list, join, feedback (mounted separately from matching)
    path("api/sessions/", include((session_urlpatterns, "sessions"))),

    # Rooms — REST API for history, media, calls, close
    path("api/rooms/", include("rooms.urls", namespace="rooms")),

    # Notifications — inbox, preferences, push tokens
    path("api/notifications/", include("notifications.urls", namespace="notifications")),

    # Triage — risk assessments, safety plans, routing, wellbeing, pathways
    path("api/triage/", include("triage.urls", namespace="triage")),

    # -----------------------------------------------------------------------#
    path("api/journal/", include("journal.urls", namespace="journal")),
    path("api/gamification/", include("gamification.urls", namespace="gamification")),
    path("api/analytics/", include("analytics.urls", namespace="analytics")),
    path("api/resources/", include("resources.urls", namespace="resources")),   # <-- ADDED
    #
    # Other apps (ai, licensing, moderation, organizations, payments)
    # are admin-only for now. Add API paths when they expose endpoints.
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)