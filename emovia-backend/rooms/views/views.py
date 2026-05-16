"""
rooms/views/views.py

REST API views for the rooms app.

Endpoints
---------
  GET  /api/rooms/<room_id>/                  — room detail + presence
  GET  /api/rooms/<room_id>/messages/         — paginated message history
  POST /api/rooms/<room_id>/messages/media/   — upload media (image/file/audio)
  POST /api/rooms/<room_id>/close/            — close room and sync to MatchSession
  GET  /api/rooms/<room_id>/calls/            — list calls in room
  GET  /api/rooms/<room_id>/calls/<call_id>/  — call detail + signals (for reconnect)

Real-time chat (WebSocket)
--------------------------
  ws://host/ws/rooms/<room_id>/?token=<jwt>

The REST API is for history fetch, media upload, and admin operations.
All real-time events go through the WebSocket consumer.

Security
--------
  - Every view checks that the requesting user is a participant.
  - Media uploads are validated for size and MIME type before accepting.
  - Room close is idempotent — calling it twice is safe.
"""
from __future__ import annotations

import logging
import mimetypes
import os
import uuid

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.pagination import CursorPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.permissions import IsActiveUser
from rooms.models import (
    Room,
    RoomStatus,
    Message,
    MessageType,
    MessageReceipt,
    ReceiptStatus,
    CallSession,
)
from rooms.serializers import (
    RoomSerializer,
    MessageHistorySerializer,
    CallSessionSerializer,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------

class MessageCursorPagination(CursorPagination):
    """
    Cursor-based pagination for message history.
    Older messages are fetched by scrolling up (reverse chronological cursor).
    Default page size: 50 messages. Max: 100.
    """
    page_size              = 50
    page_size_query_param  = "page_size"
    max_page_size          = 100
    ordering               = "-created_at"   # newest first; client reverses for display


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MAX_MEDIA_BYTES = 25 * 1024 * 1024   # 25 MB

ALLOWED_MIMES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "audio/mpeg", "audio/ogg", "audio/webm", "audio/mp4",
    "video/mp4",  "video/webm",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
}


def _is_participant(room: Room, user) -> bool:
    return user.pk in (room.client_id, room.peer_id)


def _get_room_or_404(room_id: str, user) -> tuple[Room | None, Response | None]:
    """Return (room, None) on success, (None, error_response) on failure."""
    try:
        room = Room.objects.select_related("client", "peer").get(room_id=room_id)
    except (Room.DoesNotExist, ValueError):
        return None, Response(
            {"error": True, "code": "not_found", "detail": "Room not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if not _is_participant(room, user):
        return None, Response(
            {"error": True, "code": "forbidden", "detail": "Not a participant of this room."},
            status=status.HTTP_403_FORBIDDEN,
        )

    return room, None


def _notify_ws(group: str, payload: dict) -> None:
    """Fire-and-forget WebSocket group_send (no-op if channels not wired)."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if layer:
            async_to_sync(layer.group_send)(group, payload)
    except Exception as exc:
        logger.debug("_notify_ws no-op (%s): %s", group, exc)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

class RoomDetailView(APIView):
    """
    GET /api/rooms/<room_id>/

    Returns room state, presence flags, unread count, and latest participants.
    Used by the frontend to hydrate the chat UI on page load.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        serializer = RoomSerializer(room, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class MessageHistoryView(APIView):
    """
    GET /api/rooms/<room_id>/messages/

    Paginated message history (cursor-based, newest-first).
    Marks fetched messages as DELIVERED for the requesting user.

    Query params:
      cursor     — pagination cursor (opaque)
      page_size  — messages per page (default 50, max 100)
      before     — ISO datetime upper bound (load older messages)
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        qs = (
            Message.objects
            .filter(room=room)
            .select_related("sender")
            .prefetch_related("receipts")
            .order_by("-created_at")
        )

        # Optional upper-bound filter
        before = request.query_params.get("before")
        if before:
            try:
                from django.utils.dateparse import parse_datetime
                dt = parse_datetime(before)
                if dt:
                    qs = qs.filter(created_at__lt=dt)
            except Exception:
                pass

        paginator = MessageCursorPagination()
        page      = paginator.paginate_queryset(qs, request, view=self)

        if page is not None:
            # Mark fetched messages as delivered
            self._mark_delivered(page, request.user)
            serializer = MessageHistorySerializer(
                page, many=True, context={"request": request},
            )
            return paginator.get_paginated_response(serializer.data)

        self._mark_delivered(list(qs), request.user)
        serializer = MessageHistorySerializer(
            qs, many=True, context={"request": request},
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    @staticmethod
    def _mark_delivered(messages, user):
        """Bulk-mark messages as delivered for the user (skip their own)."""
        ids = [
            m.id for m in messages
            if m.sender_id != user.pk and not m.is_deleted
        ]
        if not ids:
            return

        receipts = MessageReceipt.objects.filter(
            message_id__in = ids,
            user           = user,
            status         = ReceiptStatus.SENT,
        )
        for r in receipts:
            r.mark_delivered()


class MediaUploadView(APIView):
    """
    POST /api/rooms/<room_id>/messages/media/

    Upload an image, audio clip, or file attachment.
    Returns a media_url that the client includes in a subsequent WebSocket
    chat.message event with message_type = image|audio|file.

    The actual message is created by the WebSocket consumer, NOT here.
    This endpoint only handles the file upload.

    Limits:
      - Max 25 MB per file
      - Allowed MIME types: see ALLOWED_MIMES
    """
    permission_classes = [IsActiveUser]
    parser_classes     = [MultiPartParser, FormParser]

    def post(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        if room.status == RoomStatus.CLOSED:
            return Response(
                {"error": True, "code": "room_closed", "detail": "Room is closed."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file = request.FILES.get("file")
        if not file:
            return Response(
                {"error": True, "code": "no_file", "detail": "No file provided."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Size check
        if file.size > MAX_MEDIA_BYTES:
            return Response(
                {
                    "error":  True,
                    "code":   "file_too_large",
                    "detail": f"File exceeds the {MAX_MEDIA_BYTES // (1024*1024)} MB limit.",
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        # MIME check
        mime, _ = mimetypes.guess_type(file.name)
        if mime not in ALLOWED_MIMES:
            return Response(
                {
                    "error":  True,
                    "code":   "unsupported_media",
                    "detail": f"File type '{mime}' is not allowed.",
                },
                status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            )

        # Build storage path: rooms/<room_id>/<uuid>.<ext>
        ext      = os.path.splitext(file.name)[1].lower()
        filename = f"rooms/{room_id}/{uuid.uuid4()}{ext}"
        saved    = default_storage.save(filename, file)
        url      = default_storage.url(saved)

        logger.info(
            "MediaUploadView: user %s uploaded %s (%d bytes) to %s",
            request.user.pk, mime, file.size, saved,
        )

        return Response(
            {
                "media_url":  url,
                "media_key":  saved,
                "media_mime": mime,
                "media_size": file.size,
            },
            status=status.HTTP_201_CREATED,
        )


class RoomCloseView(APIView):
    """
    POST /api/rooms/<room_id>/close/

    Closes the room and synchronises analytics back to the MatchSession.
    Broadcasts "room.closed" to all connected WebSocket clients.

    Idempotent — calling it on an already-closed room returns 200.
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        if room.status == RoomStatus.CLOSED:
            return Response(
                {"detail": "Room is already closed.", "room_id": str(room.room_id)},
                status=status.HTTP_200_OK,
            )

        with transaction.atomic():
            # Calculate duration
            duration = 0
            if room.opened_at:
                duration = int((timezone.now() - room.opened_at).total_seconds())

            room.close(duration_seconds=duration)

            # Sync analytics back to MatchSession
            try:
                from matching.models import MatchSession
                session = MatchSession.objects.get(room_id=room.room_id)
                if session.status not in ("completed", "cancelled"):
                    session.complete()
                session.session_duration_seconds = duration
                session.message_count            = room.message_count
                session.save(update_fields=[
                    "session_duration_seconds", "message_count", "updated_at",
                ])
            except Exception as exc:
                logger.warning("RoomCloseView: could not sync to MatchSession: %s", exc)

        # Notify connected WebSocket clients
        _notify_ws(
            f"room_{room.room_id}",
            {"type": "room.closed", "reason": "Session ended by participant."},
        )

        logger.info("Room %s closed by user %s (duration=%ds)", room.room_id, request.user.pk, duration)

        return Response(
            {
                "detail":           "Room closed.",
                "room_id":          str(room.room_id),
                "duration_seconds": duration,
                "message_count":    room.message_count,
            },
            status=status.HTTP_200_OK,
        )


class CallListView(APIView):
    """
    GET /api/rooms/<room_id>/calls/

    List all calls in a room (most recent first).
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        calls = (
            CallSession.objects
            .filter(room=room)
            .select_related("initiator")
            .order_by("-created_at")
        )
        serializer = CallSessionSerializer(calls, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class CallDetailView(APIView):
    """
    GET /api/rooms/<room_id>/calls/<call_id>/

    Returns call detail including all WebRTC signals.
    Used by reconnecting peers to replay the SDP/ICE negotiation.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, room_id: str, call_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        try:
            call = (
                CallSession.objects
                .select_related("initiator")
                .prefetch_related("signals")
                .get(id=call_id, room=room)
            )
        except (CallSession.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Call not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = CallSessionSerializer(call)
        return Response(serializer.data, status=status.HTTP_200_OK)


class UnreadCountView(APIView):
    """
    GET /api/rooms/<room_id>/unread/

    Returns the number of unread messages for the requesting user.
    Lightweight poll for notification badges.
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, room_id: str) -> Response:
        room, err = _get_room_or_404(room_id, request.user)
        if err:
            return err

        count = (
            MessageReceipt.objects
            .filter(
                message__room = room,
                user          = request.user,
            )
            .exclude(status=ReceiptStatus.READ)
            .count()
        )

        return Response({"room_id": str(room.room_id), "unread_count": count})