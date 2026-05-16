"""
notifications/consumers/notification_consumer.py

Django Channels WebSocket consumer for real-time in-app notifications.

This consumer runs on the user's PERSONAL WebSocket channel — not a room
channel. It receives events from the notification service layer and pushes
them to the connected browser tab.

WebSocket URL:
  ws://host/ws/notifications/?token=<jwt_access_token>

The same JWTAuthMiddleware used by the rooms consumer handles auth here.
A user can have multiple tabs open — all receive the same events via
the personal channel group:  user_{user_id}

Inbound events (client → server)
---------------------------------
  { "type": "notification.read",      "notification_id": "uuid" }
  { "type": "notification.read_all" }
  { "type": "notification.archive",   "notification_id": "uuid" }
  { "type": "ping" }                  → { "type": "pong" }

Outbound events (server → client)
----------------------------------
  { "type": "notification.new",       ...notification fields... }
  { "type": "notification.unread_count", "count": N }
  { "type": "notification.read",      "notification_id": "uuid" }
  { "type": "notification.read_all" }
  { "type": "pong" }
  { "type": "error",                  "code": "...", "detail": "..." }
"""
from __future__ import annotations

import json
import logging

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

logger = logging.getLogger(__name__)


class NotificationConsumer(AsyncWebsocketConsumer):
    """
    Personal WebSocket channel for in-app notification delivery.

    Group name: user_{user_id}
    This is the SAME group name that the notification service uses when it
    calls group_send — so notifications dispatched by the service arrive
    here automatically.
    """

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def connect(self):
        self.user = self.scope.get("user")

        if not self.user or not self.user.is_authenticated:
            await self.close(code=4001)
            return

        if not self.user.is_active or getattr(self.user, "deleted_at", None):
            await self.close(code=4003)
            return

        self.group_name = f"user_{self.user.pk}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        # Send current unread count on connect so the UI can badge immediately
        count = await self._get_unread_count()
        await self.send(text_data=json.dumps({
            "type":  "notification.unread_count",
            "count": count,
        }))

        logger.info(
            "NotificationConsumer: user %s connected (channel=%s)",
            self.user.pk, self.channel_name,
        )

    async def disconnect(self, close_code: int):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
        logger.info(
            "NotificationConsumer: user %s disconnected (code=%s)",
            getattr(self.user, "pk", "?"), close_code,
        )

    # ------------------------------------------------------------------
    # Inbound dispatcher
    # ------------------------------------------------------------------

    async def receive(self, text_data: str):
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            await self._send_error("invalid_json", "Message must be valid JSON.")
            return

        event_type = data.get("type", "")

        handlers = {
            "notification.read":    self._handle_read,
            "notification.read_all": self._handle_read_all,
            "notification.archive": self._handle_archive,
            "ping":                 self._handle_ping,
        }
        handler = handlers.get(event_type)
        if handler:
            await handler(data)
        else:
            await self._send_error("unknown_event", f"Unknown event type: '{event_type}'.")

    # ------------------------------------------------------------------
    # Inbound handlers
    # ------------------------------------------------------------------

    async def _handle_read(self, data: dict):
        notification_id = data.get("notification_id", "")
        if not notification_id:
            await self._send_error("missing_field", "notification_id is required.")
            return
        await self._mark_read(notification_id)
        count = await self._get_unread_count()
        await self.send(text_data=json.dumps({
            "type":              "notification.read",
            "notification_id":   notification_id,
            "unread_count":      count,
        }))

    async def _handle_read_all(self, data: dict):
        await self._mark_all_read()
        await self.send(text_data=json.dumps({
            "type":         "notification.read_all",
            "unread_count": 0,
        }))

    async def _handle_archive(self, data: dict):
        notification_id = data.get("notification_id", "")
        if not notification_id:
            await self._send_error("missing_field", "notification_id is required.")
            return
        await self._archive(notification_id)
        count = await self._get_unread_count()
        await self.send(text_data=json.dumps({
            "type":            "notification.archived",
            "notification_id": notification_id,
            "unread_count":    count,
        }))

    async def _handle_ping(self, data: dict):
        await self.send(text_data=json.dumps({"type": "pong"}))

    # ------------------------------------------------------------------
    # Outbound handlers (called by channel layer group_send)
    # Method names must match the "type" field with dots → underscores.
    # ------------------------------------------------------------------

    async def notification_new(self, event: dict):
        """New notification pushed by the notification service."""
        await self.send(text_data=json.dumps({
            "type":              "notification.new",
            "notification_id":   event.get("notification_id"),
            "notification_type": event.get("notification_type"),
            "priority":          event.get("priority"),
            "title":             event.get("title"),
            "body":              event.get("body"),
            "channel_data":      event.get("channel_data", {}),
            "created_at":        event.get("created_at"),
        }))

        # Immediately push updated unread count
        count = await self._get_unread_count()
        await self.send(text_data=json.dumps({
            "type":  "notification.unread_count",
            "count": count,
        }))

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    async def _send_error(self, code: str, detail: str):
        await self.send(text_data=json.dumps({
            "type":   "error",
            "code":   code,
            "detail": detail,
        }))

    # ------------------------------------------------------------------
    # DB helpers
    # ------------------------------------------------------------------

    @sync_to_async
    def _get_unread_count(self) -> int:
        from notifications.services.notification_service import get_unread_count
        return get_unread_count(self.user)

    @sync_to_async
    def _mark_read(self, notification_id: str) -> None:
        from notifications.services.notification_service import mark_read
        mark_read(notification_id, self.user)

    @sync_to_async
    def _mark_all_read(self) -> None:
        from notifications.services.notification_service import mark_all_read
        mark_all_read(self.user)

    @sync_to_async
    def _archive(self, notification_id: str) -> None:
        from notifications.services.notification_service import archive
        archive(notification_id, self.user)