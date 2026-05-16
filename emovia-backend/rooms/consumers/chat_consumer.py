"""
rooms/consumers/chat_consumer.py

Django Channels WebSocket consumer for real-time chat rooms.

Handles every real-time event:
  - Connection / disconnection (presence tracking)
  - Chat messages (text, image, file, audio)
  - Message delivery receipts (sent → delivered → read)
  - Typing indicators (start / stop)
  - Message editing and soft-deletion
  - Room close
  - WebRTC call signaling (delegated to CallConsumer but kept in one file
    for deployments without a second endpoint)

WebSocket URL
  ws://host/ws/rooms/<room_id>/

Authentication
  JWT token passed as query param:  ?token=<access_token>
  We use a custom middleware (JWTAuthMiddleware) to authenticate.
  Unauthenticated connections are rejected with 4001.

Message framing (all JSON):
  Incoming (client → server):
    { "type": "chat.message",    "content": "…", "client_id": "uuid", "message_type": "text" }
    { "type": "chat.read",       "message_ids": ["uuid", …] }
    { "type": "typing.start" }
    { "type": "typing.stop"  }
    { "type": "message.edit",    "message_id": "uuid", "content": "new text" }
    { "type": "message.delete",  "message_id": "uuid" }
    { "type": "room.leave" }
    { "type": "call.initiate",   "call_type": "audio"|"video" }
    { "type": "call.answer",     "call_id": "uuid" }
    { "type": "call.decline",    "call_id": "uuid" }
    { "type": "call.end",        "call_id": "uuid" }
    { "type": "call.signal",     "call_id": "uuid", "signal_type": "offer"|"answer"|"ice", "payload": {…} }

  Outgoing (server → client):
    { "type": "chat.message",    "message": <MessagePayload> }
    { "type": "receipt.update",  "message_id": "uuid", "status": "delivered"|"read", "user_id": "uuid" }
    { "type": "typing.update",   "user_id": "uuid", "is_typing": true|false }
    { "type": "presence.update", "user_id": "uuid", "online": true|false }
    { "type": "message.edited",  "message_id": "uuid", "content": "…", "edited_at": "…" }
    { "type": "message.deleted", "message_id": "uuid" }
    { "type": "room.closed",     "reason": "…" }
    { "type": "error",           "code": "…", "detail": "…" }
    { "type": "call.incoming",   "call_id": "uuid", "call_type": "…", "initiator_id": "uuid" }
    { "type": "call.answered",   "call_id": "uuid" }
    { "type": "call.declined",   "call_id": "uuid" }
    { "type": "call.ended",      "call_id": "uuid" }
    { "type": "call.signal",     "call_id": "uuid", "signal_type": "…", "payload": {…}, "sender_id": "uuid" }
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def _message_payload(msg) -> dict:
    """Serialise a Message ORM instance to the wire format."""
    return {
        "id":           str(msg.id),
        "room_id":      str(msg.room_id),
        "sender_id":    str(msg.sender_id) if msg.sender_id else None,
        "message_type": msg.message_type,
        "content":      msg.content if not msg.is_deleted else "",
        "media_url":    msg.media_url,
        "media_mime":   msg.media_mime,
        "media_size":   msg.media_size,
        "client_id":    msg.client_id,
        "is_deleted":   msg.is_deleted,
        "is_edited":    msg.is_edited,
        "created_at":   _iso(msg.created_at),
        "edited_at":    _iso(msg.edited_at),
    }


# ---------------------------------------------------------------------------
# Consumer
# ---------------------------------------------------------------------------

class ChatConsumer(AsyncWebsocketConsumer):
    """
    Full-featured async WebSocket consumer for a single chat room.

    Each consumer instance represents one browser tab / app connection.
    Multiple connections from the same user (e.g. two tabs) are supported —
    each is an independent channel; the group fan-out handles delivery.

    Channel group naming
    --------------------
    room_{room_id}          — all participants of the room
    user_{user_id}          — private channel per user (for receipts, call events)
    """

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    async def connect(self):
        """
        Authenticate the user, verify room membership, and join the channel group.

        Rejection codes:
          4001 — not authenticated
          4003 — not a participant of this room
          4004 — room not found
          4410 — room is closed
        """
        self.room_id   = self.scope["url_route"]["kwargs"]["room_id"]
        self.user      = self.scope.get("user")
        self.room      = None
        self.group_name = f"room_{self.room_id}"

        # Auth
        if not self.user or not self.user.is_authenticated:
            await self.close(code=4001)
            return

        # Load room
        self.room = await self._get_room(self.room_id)
        if self.room is None:
            await self.close(code=4004)
            return

        # Verify participant
        if not await self._is_participant(self.room, self.user):
            await self.close(code=4003)
            return

        # Reject closed rooms
        from rooms.models import RoomStatus
        if self.room.status == RoomStatus.CLOSED:
            await self.close(code=4410)
            return

        # Join channel group
        await self.channel_layer.group_add(self.group_name, self.channel_name)

        # Join personal group (for private receipt / call events)
        self.user_group = f"user_{self.user.pk}"
        await self.channel_layer.group_add(self.user_group, self.channel_name)

        await self.accept()

        # Update presence
        await self._update_presence(connected=True)

        # Broadcast join to room
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":    "presence.update",
                "user_id": str(self.user.pk),
                "online":  True,
            },
        )

        # Mark all undelivered messages as delivered for this user
        await self._bulk_deliver_pending(self.user, self.room)

        logger.info(
            "ChatConsumer: user %s connected to room %s (channel=%s)",
            self.user.pk, self.room_id, self.channel_name,
        )

    async def disconnect(self, close_code: int):
        if not hasattr(self, "group_name"):
            return

        # Update presence
        if self.room and self.user and self.user.is_authenticated:
            await self._update_presence(connected=False)
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type":    "presence.update",
                    "user_id": str(self.user.pk),
                    "online":  False,
                },
            )
            # Auto-stop typing on disconnect
            await self._stop_typing()

        await self.channel_layer.group_discard(self.group_name, self.channel_name)
        if hasattr(self, "user_group"):
            await self.channel_layer.group_discard(self.user_group, self.channel_name)

        logger.info(
            "ChatConsumer: user %s disconnected from room %s (code=%s)",
            getattr(self.user, "pk", "?"), self.room_id, close_code,
        )

    # ------------------------------------------------------------------
    # Incoming message dispatcher
    # ------------------------------------------------------------------

    async def receive(self, text_data: str):
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            await self._send_error("invalid_json", "Message must be valid JSON.")
            return

        event_type = data.get("type", "")

        handlers = {
            "chat.message":   self._handle_chat_message,
            "chat.read":      self._handle_read_receipt,
            "typing.start":   self._handle_typing_start,
            "typing.stop":    self._handle_typing_stop,
            "message.edit":   self._handle_message_edit,
            "message.delete": self._handle_message_delete,
            "room.leave":     self._handle_room_leave,
            "call.initiate":  self._handle_call_initiate,
            "call.answer":    self._handle_call_answer,
            "call.decline":   self._handle_call_decline,
            "call.end":       self._handle_call_end,
            "call.signal":    self._handle_call_signal,
        }

        handler = handlers.get(event_type)
        if handler:
            await handler(data)
        else:
            await self._send_error("unknown_event", f"Unknown event type: '{event_type}'.")

    # ------------------------------------------------------------------
    # Handlers — inbound
    # ------------------------------------------------------------------

    async def _handle_chat_message(self, data: dict):
        """Save message, persist receipts, broadcast to room group."""
        content      = (data.get("content") or "").strip()
        message_type = data.get("message_type", "text")
        client_id    = data.get("client_id", "")
        media_url    = data.get("media_url", "")
        media_mime   = data.get("media_mime", "")
        media_size   = data.get("media_size")

        if message_type == "text" and not content:
            await self._send_error("empty_message", "Message content cannot be empty.")
            return

        if not self.room.is_open:
            await self._send_error("room_closed", "This room is closed.")
            return

        # Idempotency: reject duplicate client_id
        if client_id:
            existing = await self._get_message_by_client_id(client_id)
            if existing:
                await self.send(text_data=json.dumps({
                    "type":    "chat.message",
                    "message": _message_payload(existing),
                }))
                return

        # Persist
        msg = await self._save_message(
            room         = self.room,
            sender       = self.user,
            message_type = message_type,
            content      = content,
            client_id    = client_id,
            media_url    = media_url,
            media_mime   = media_mime,
            media_size   = media_size,
        )

        # Create receipts for both participants
        await self._create_receipts(msg, self.room)

        payload = _message_payload(msg)

        # Fan-out to the room group (all connected clients including sender)
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":    "chat.message",
                "message": payload,
            },
        )

        # Immediately upgrade sender's receipt to READ (they wrote it)
        await self._mark_receipt(msg, self.user, "read")
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":       "receipt.update",
                "message_id": str(msg.id),
                "status":     "read",
                "user_id":    str(self.user.pk),
            },
        )

    async def _handle_read_receipt(self, data: dict):
        """Mark a batch of messages as read by this user."""
        message_ids = data.get("message_ids", [])
        if not message_ids:
            return

        updated = await self._bulk_mark_read(message_ids, self.user)

        # Notify the room so senders can upgrade their tick state
        for msg_id in updated:
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type":       "receipt.update",
                    "message_id": msg_id,
                    "status":     "read",
                    "user_id":    str(self.user.pk),
                },
            )

    async def _handle_typing_start(self, data: dict):
        await self._start_typing()
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":      "typing.update",
                "user_id":   str(self.user.pk),
                "is_typing": True,
            },
        )

    async def _handle_typing_stop(self, data: dict):
        await self._stop_typing()
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":      "typing.update",
                "user_id":   str(self.user.pk),
                "is_typing": False,
            },
        )

    async def _handle_message_edit(self, data: dict):
        message_id  = data.get("message_id", "")
        new_content = (data.get("content") or "").strip()

        if not new_content:
            await self._send_error("empty_content", "Edited message cannot be empty.")
            return

        msg = await self._get_own_message(message_id, self.user)
        if not msg:
            await self._send_error("not_found", "Message not found or not yours.")
            return

        if msg.message_type != "text":
            await self._send_error("not_editable", "Only text messages can be edited.")
            return

        await self._edit_message(msg, new_content)

        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":       "message.edited",
                "message_id": str(msg.id),
                "content":    new_content,
                "edited_at":  _iso(msg.edited_at),
            },
        )

    async def _handle_message_delete(self, data: dict):
        message_id = data.get("message_id", "")

        msg = await self._get_own_message(message_id, self.user)
        if not msg:
            await self._send_error("not_found", "Message not found or not yours.")
            return

        await self._soft_delete_message(msg)

        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":       "message.deleted",
                "message_id": str(msg.id),
            },
        )

    async def _handle_room_leave(self, data: dict):
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":    "presence.update",
                "user_id": str(self.user.pk),
                "online":  False,
            },
        )
        await self.close()

    # ------------------------------------------------------------------
    # WebRTC call handlers
    # ------------------------------------------------------------------

    async def _handle_call_initiate(self, data: dict):
        call_type = data.get("call_type", "audio")
        if call_type not in ("audio", "video"):
            await self._send_error("invalid_call_type", "call_type must be 'audio' or 'video'.")
            return

        # Only one active call allowed per room
        active = await self._get_active_call(self.room)
        if active:
            await self._send_error("call_active", "A call is already in progress.")
            return

        call = await self._create_call(self.room, self.user, call_type)

        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":         "call.incoming",
                "call_id":      str(call.id),
                "call_type":    call_type,
                "initiator_id": str(self.user.pk),
            },
        )

    async def _handle_call_answer(self, data: dict):
        call_id = data.get("call_id", "")
        call    = await self._get_call(call_id)
        if not call:
            await self._send_error("not_found", "Call not found.")
            return

        await self._answer_call(call)

        await self.channel_layer.group_send(
            self.group_name,
            {"type": "call.answered", "call_id": call_id},
        )

    async def _handle_call_decline(self, data: dict):
        call_id = data.get("call_id", "")
        call    = await self._get_call(call_id)
        if not call:
            return

        await self._decline_call(call)

        await self.channel_layer.group_send(
            self.group_name,
            {"type": "call.declined", "call_id": call_id},
        )

    async def _handle_call_end(self, data: dict):
        call_id = data.get("call_id", "")
        call    = await self._get_call(call_id)
        if not call:
            return

        await self._end_call(call)

        await self.channel_layer.group_send(
            self.group_name,
            {"type": "call.ended", "call_id": call_id},
        )

    async def _handle_call_signal(self, data: dict):
        """Forward a WebRTC SDP/ICE signal to the other participant."""
        call_id     = data.get("call_id", "")
        signal_type = data.get("signal_type", "")
        payload     = data.get("payload", {})

        if signal_type not in ("offer", "answer", "ice", "reconnect"):
            await self._send_error("invalid_signal", f"Unknown signal type '{signal_type}'.")
            return

        call = await self._get_call(call_id)
        if not call:
            await self._send_error("not_found", "Call not found.")
            return

        # Persist signal for reconnect replay
        await self._save_signal(call, self.user, signal_type, payload)

        # Relay to the room group (the other peer's consumer will receive it)
        await self.channel_layer.group_send(
            self.group_name,
            {
                "type":        "call.signal",
                "call_id":     call_id,
                "signal_type": signal_type,
                "payload":     payload,
                "sender_id":   str(self.user.pk),
            },
        )

    # ------------------------------------------------------------------
    # Outbound event handlers (called by channel layer group_send)
    # These methods MUST match the "type" field in group_send payloads,
    # with dots replaced by underscores (Django Channels convention).
    # ------------------------------------------------------------------

    async def chat_message(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":    "chat.message",
            "message": event["message"],
        }))
        # Mark incoming message as delivered (we received the fan-out)
        msg_id    = event["message"].get("id")
        sender_id = event["message"].get("sender_id")
        if msg_id and sender_id != str(self.user.pk):
            await self._mark_receipt_by_id(msg_id, self.user, "delivered")
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type":       "receipt.update",
                    "message_id": msg_id,
                    "status":     "delivered",
                    "user_id":    str(self.user.pk),
                },
            )

    async def receipt_update(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":       "receipt.update",
            "message_id": event["message_id"],
            "status":     event["status"],
            "user_id":    event["user_id"],
        }))

    async def typing_update(self, event: dict):
        # Don't echo back to the person who is typing
        if event["user_id"] == str(self.user.pk):
            return
        await self.send(text_data=json.dumps({
            "type":      "typing.update",
            "user_id":   event["user_id"],
            "is_typing": event["is_typing"],
        }))

    async def presence_update(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":    "presence.update",
            "user_id": event["user_id"],
            "online":  event["online"],
        }))

    async def message_edited(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":       "message.edited",
            "message_id": event["message_id"],
            "content":    event["content"],
            "edited_at":  event["edited_at"],
        }))

    async def message_deleted(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":       "message.deleted",
            "message_id": event["message_id"],
        }))

    async def room_closed(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":   "room.closed",
            "reason": event.get("reason", "Session ended."),
        }))
        await self.close()

    async def call_incoming(self, event: dict):
        await self.send(text_data=json.dumps({
            "type":         "call.incoming",
            "call_id":      event["call_id"],
            "call_type":    event["call_type"],
            "initiator_id": event["initiator_id"],
        }))

    async def call_answered(self, event: dict):
        await self.send(text_data=json.dumps({"type": "call.answered", "call_id": event["call_id"]}))

    async def call_declined(self, event: dict):
        await self.send(text_data=json.dumps({"type": "call.declined", "call_id": event["call_id"]}))

    async def call_ended(self, event: dict):
        await self.send(text_data=json.dumps({"type": "call.ended", "call_id": event["call_id"]}))

    async def call_signal(self, event: dict):
        # Don't relay back to the sender
        if event.get("sender_id") == str(self.user.pk):
            return
        await self.send(text_data=json.dumps({
            "type":        "call.signal",
            "call_id":     event["call_id"],
            "signal_type": event["signal_type"],
            "payload":     event["payload"],
            "sender_id":   event["sender_id"],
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
    # DB helpers (sync_to_async wrappers)
    # ------------------------------------------------------------------

    @sync_to_async
    def _get_room(self, room_id: str):
        from rooms.models import Room
        try:
            return (
                Room.objects
                .select_related("client", "peer")
                .get(room_id=room_id)
            )
        except (Room.DoesNotExist, Exception):
            return None

    @sync_to_async
    def _is_participant(self, room, user) -> bool:
        return user.pk in (room.client_id, room.peer_id)

    @sync_to_async
    def _update_presence(self, connected: bool):
        self.room.refresh_from_db()
        self.room.update_presence(self.user, connected)

    @sync_to_async
    def _save_message(self, *, room, sender, message_type, content,
                      client_id, media_url, media_mime, media_size):
        from rooms.models import Message
        return Message.objects.create(
            room         = room,
            sender       = sender,
            message_type = message_type,
            content      = content,
            client_id    = client_id or "",
            media_url    = media_url or "",
            media_mime   = media_mime or "",
            media_size   = media_size,
        )

    @sync_to_async
    def _create_receipts(self, msg, room):
        from rooms.models import MessageReceipt, ReceiptStatus
        participants = [room.client_id, room.peer_id]
        for uid in participants:
            status = ReceiptStatus.READ if uid == msg.sender_id else ReceiptStatus.SENT
            MessageReceipt.objects.get_or_create(
                message_id = msg.id,
                user_id    = uid,
                defaults   = {"status": status},
            )

    @sync_to_async
    def _mark_receipt(self, msg, user, status: str):
        from rooms.models import MessageReceipt, ReceiptStatus
        receipt, _ = MessageReceipt.objects.get_or_create(
            message=msg, user=user,
            defaults={"status": ReceiptStatus.SENT},
        )
        if status == "delivered":
            receipt.mark_delivered()
        elif status == "read":
            receipt.mark_read()

    @sync_to_async
    def _mark_receipt_by_id(self, message_id: str, user, status: str):
        from rooms.models import MessageReceipt, ReceiptStatus
        try:
            receipt = MessageReceipt.objects.get(
                message_id=message_id, user=user,
            )
        except MessageReceipt.DoesNotExist:
            receipt = MessageReceipt.objects.create(
                message_id=message_id, user=user, status=ReceiptStatus.SENT,
            )
        if status == "delivered":
            receipt.mark_delivered()
        elif status == "read":
            receipt.mark_read()

    @sync_to_async
    def _bulk_mark_read(self, message_ids: list, user) -> list[str]:
        from rooms.models import MessageReceipt, ReceiptStatus
        receipts = MessageReceipt.objects.filter(
            message_id__in = message_ids,
            user           = user,
        ).exclude(status=ReceiptStatus.READ)

        updated = []
        for receipt in receipts:
            receipt.mark_read()
            updated.append(str(receipt.message_id))
        return updated

    @sync_to_async
    def _bulk_deliver_pending(self, user, room):
        from rooms.models import MessageReceipt, ReceiptStatus
        receipts = MessageReceipt.objects.filter(
            message__room = room,
            user          = user,
            status        = ReceiptStatus.SENT,
        ).exclude(message__sender=user)

        for receipt in receipts:
            receipt.mark_delivered()

    @sync_to_async
    def _get_message_by_client_id(self, client_id: str):
        from rooms.models import Message
        try:
            return Message.objects.get(room=self.room, client_id=client_id)
        except Message.DoesNotExist:
            return None

    @sync_to_async
    def _get_own_message(self, message_id: str, user):
        from rooms.models import Message
        try:
            return Message.objects.get(
                id         = message_id,
                sender     = user,
                room       = self.room,
                soft_deleted_at__isnull = True,
            )
        except (Message.DoesNotExist, Exception):
            return None

    @sync_to_async
    def _edit_message(self, msg, new_content: str):
        msg.edit(new_content)

    @sync_to_async
    def _soft_delete_message(self, msg):
        msg.soft_delete()

    @sync_to_async
    def _start_typing(self):
        from rooms.models import TypingEvent
        TypingEvent.objects.update_or_create(
            room=self.room,
            user=self.user,
            defaults={"started_at": timezone.now(), "stopped_at": None},
        )

    @sync_to_async
    def _stop_typing(self):
        from rooms.models import TypingEvent
        TypingEvent.objects.filter(room=self.room, user=self.user).update(
            stopped_at=timezone.now(),
        )

    # ---- Call helpers ------------------------------------------------

    @sync_to_async
    def _get_active_call(self, room):
        from rooms.models import CallSession, CallStatus
        return CallSession.objects.filter(
            room   = room,
            status__in = [CallStatus.RINGING, CallStatus.ACTIVE],
        ).first()

    @sync_to_async
    def _create_call(self, room, initiator, call_type: str):
        from rooms.models import CallSession
        return CallSession.objects.create(
            room      = room,
            initiator = initiator,
            call_type = call_type,
        )

    @sync_to_async
    def _get_call(self, call_id: str):
        from rooms.models import CallSession
        try:
            return CallSession.objects.get(id=call_id, room=self.room)
        except (CallSession.DoesNotExist, Exception):
            return None

    @sync_to_async
    def _answer_call(self, call):
        call.answer()

    @sync_to_async
    def _decline_call(self, call):
        call.decline()

    @sync_to_async
    def _end_call(self, call):
        call.end()

    @sync_to_async
    def _save_signal(self, call, sender, signal_type: str, payload: dict):
        from rooms.models import CallSignal
        CallSignal.objects.create(
            call        = call,
            sender      = sender,
            signal_type = signal_type,
            payload     = payload,
        )