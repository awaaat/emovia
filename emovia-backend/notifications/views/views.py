"""
notifications/views/views.py

REST API views for the notifications app.

Endpoints
---------
  GET  /api/notifications/                          — paginated inbox
  GET  /api/notifications/unread-count/             — badge count
  POST /api/notifications/mark-read/                — mark read (bulk or all)
  POST /api/notifications/<id>/archive/             — archive one notification
  GET  /api/notifications/preferences/              — get all preferences
  PATCH /api/notifications/preferences/             — update one preference
  PATCH /api/notifications/preferences/bulk/        — bulk update (e.g. disable all email)
  POST  /api/notifications/push-tokens/             — register device token
  DELETE /api/notifications/push-tokens/            — remove device token (logout)

Real-time delivery
------------------
  WebSocket: ws://host/ws/notifications/?token=<jwt>
  See: notifications/consumers/notification_consumer.py

Security
--------
  All endpoints require IsActiveUser.
  Users can only see and manage their own notifications.
  Notification IDs are UUIDs — no sequential enumeration possible.

Pagination
----------
  Inbox uses cursor-based pagination (newest first). Default page 30, max 100.
  Archived notifications are excluded from the default inbox; pass ?archived=true.
"""
from __future__ import annotations

import logging

from rest_framework import status
from rest_framework.pagination import CursorPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsActiveUser
from notifications.models import (
    Notification,
    NotificationChannel,
    NotificationType,
)
from notifications.serializers import (
    NotificationListSerializer,
    NotificationSerializer,
    NotificationPreferenceSerializer,
    UpdatePreferenceSerializer,
    BulkUpdatePreferenceSerializer,
    RegisterPushTokenSerializer,
    RemovePushTokenSerializer,
    UnreadCountSerializer,
    MarkReadSerializer,
)
from notifications.services.notification_service import (
    mark_read,
    mark_all_read,
    archive,
    get_unread_count,
    get_preferences,
    update_preference,
    register_push_token,
    remove_push_token,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class NotificationCursorPagination(CursorPagination):
    page_size             = 30
    page_size_query_param = "page_size"
    max_page_size         = 100
    ordering              = "-created_at"


# ---------------------------------------------------------------------------
# Inbox
# ---------------------------------------------------------------------------

class NotificationListView(APIView):
    """
    GET /api/notifications/

    Paginated notification inbox for the authenticated user.

    Query params:
      is_read   — "true" | "false" — filter by read state
      archived  — "true" — include archived (default: exclude)
      type      — NotificationType value to filter by
      cursor    — pagination cursor
      page_size — default 30, max 100
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        qs = (
            Notification.objects
            .filter(recipient=request.user)
            .order_by("-created_at")
        )

        # Archived filter (default: hide archived)
        show_archived = request.query_params.get("archived", "").lower() == "true"
        if not show_archived:
            qs = qs.filter(is_archived=False)

        # Read/unread filter
        is_read = request.query_params.get("is_read")
        if is_read == "true":
            qs = qs.filter(is_read=True)
        elif is_read == "false":
            qs = qs.filter(is_read=False)

        # Type filter
        notif_type = request.query_params.get("type")
        if notif_type and notif_type in NotificationType.values:
            qs = qs.filter(notification_type=notif_type)

        paginator = NotificationCursorPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            serializer = NotificationListSerializer(page, many=True)
            return paginator.get_paginated_response(serializer.data)

        serializer = NotificationListSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class NotificationDetailView(APIView):
    """
    GET /api/notifications/<notification_id>/

    Returns full notification detail including channel_data.
    Marks as read on fetch.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, notification_id: str) -> Response:
        try:
            notification = Notification.objects.get(
                id        = notification_id,
                recipient = request.user,
            )
        except (Notification.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Notification not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        notification.mark_read()
        serializer = NotificationSerializer(notification)
        return Response(serializer.data, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Unread count
# ---------------------------------------------------------------------------

class UnreadCountView(APIView):
    """
    GET /api/notifications/unread-count/

    Lightweight polling endpoint for notification badge.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        count = get_unread_count(request.user)
        return Response({"unread_count": count}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Mark read
# ---------------------------------------------------------------------------

class MarkReadView(APIView):
    """
    POST /api/notifications/mark-read/

    Mark notifications as read.
    Body: { "notification_ids": ["uuid", ...] }
    If notification_ids is absent or empty, marks ALL unread as read.
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request) -> Response:
        serializer = MarkReadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = serializer.validated_data.get("notification_ids")

        if ids:
            for notification_id in ids:
                mark_read(str(notification_id), request.user)
            updated = len(ids)
        else:
            updated = mark_all_read(request.user)

        return Response(
            {"detail": f"{updated} notification(s) marked as read.", "unread_count": get_unread_count(request.user)},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------

class ArchiveNotificationView(APIView):
    """
    POST /api/notifications/<notification_id>/archive/

    Archive a single notification (implies read).
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request, notification_id: str) -> Response:
        try:
            notification = Notification.objects.get(
                id        = notification_id,
                recipient = request.user,
            )
        except (Notification.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Notification not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        notification.mark_archived()
        return Response(
            {"detail": "Notification archived.", "unread_count": get_unread_count(request.user)},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------

class NotificationPreferencesView(APIView):
    """
    GET  /api/notifications/preferences/  — full preference matrix
    PATCH /api/notifications/preferences/ — update one type × channel preference
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request) -> Response:
        prefs = get_preferences(request.user)
        return Response(prefs, status=status.HTTP_200_OK)

    def patch(self, request: Request) -> Response:
        serializer = UpdatePreferenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        pref = update_preference(
            user              = request.user,
            notification_type = data["notification_type"],
            channel           = data["channel"],
            enabled           = data["enabled"],
            quiet_hours_start = data.get("quiet_hours_start"),
            quiet_hours_end   = data.get("quiet_hours_end"),
        )
        return Response(
            NotificationPreferenceSerializer(pref).data,
            status=status.HTTP_200_OK,
        )


class BulkUpdatePreferencesView(APIView):
    """
    PATCH /api/notifications/preferences/bulk/

    Bulk update preferences.
    Body: {
      "enabled": false,
      "channel": "email",                    ← optional; applies to all if absent
      "notification_types": ["match_found"]  ← optional; applies to all if absent
    }

    Example: disable all email notifications
      PATCH { "enabled": false, "channel": "email" }

    Example: disable push for match events only
      PATCH { "enabled": false, "channel": "push", "notification_types": ["match_found", "match_accepted"] }
    """
    permission_classes = [IsActiveUser]

    def patch(self, request: Request) -> Response:
        serializer = BulkUpdatePreferenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        channels = [data["channel"]] if data.get("channel") else NotificationChannel.values
        types    = data.get("notification_types") or NotificationType.values
        enabled  = data["enabled"]

        updated = 0
        for ntype in types:
            for channel in channels:
                update_preference(
                    user              = request.user,
                    notification_type = ntype,
                    channel           = channel,
                    enabled           = enabled,
                )
                updated += 1

        return Response(
            {"detail": f"{updated} preference(s) updated."},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Push tokens
# ---------------------------------------------------------------------------

class PushTokenView(APIView):
    """
    POST   /api/notifications/push-tokens/  — register device token
    DELETE /api/notifications/push-tokens/  — remove device token (on logout)
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request) -> Response:
        serializer = RegisterPushTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        token = register_push_token(
            user        = request.user,
            token       = data["token"],
            platform    = data["platform"],
            device_name = data.get("device_name", ""),
            app_version = data.get("app_version", ""),
        )
        return Response(
            {"detail": "Push token registered.", "token_id": str(token.id)},
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request: Request) -> Response:
        serializer = RemovePushTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        remove_push_token(request.user, serializer.validated_data["token"])
        return Response({"detail": "Push token removed."}, status=status.HTTP_200_OK)