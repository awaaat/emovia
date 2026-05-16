"""
rooms/models/models.py

Real-time chat room lifecycle and message persistence for the Emovia platform.

Architecture
------------
  MatchSession (matching app) creates a room_id (UUID) when a match is made.
  When the peer accepts, the rooms app is responsible for:
    1. Creating a Room record keyed to that room_id.
    2. Handling all WebSocket connections via consumers.
    3. Persisting every Message with delivery/read receipts.
    4. Storing WebRTC signaling payloads for audio/video calls.
    5. Reporting session analytics back to MatchSession on room close.

Models
------
  Room          — one per MatchSession; tracks lifecycle state.
  Message       — every chat message, system event, or media attachment.
  MessageReceipt— per-participant delivery + read tracking (the "ticks").
  TypingEvent   — ephemeral; only written to cache, but model kept for admin/debug.
  CallSession   — WebRTC call within a room (audio or video).
  CallSignal    — SDP offer/answer and ICE candidates for WebRTC negotiation.

Design principles
-----------------
  - Messages are NEVER hard-deleted; soft_deleted_at marks moderation actions.
  - Receipts use the composite (message, user) pair as the natural key.
  - The Room FSM mirrors MatchSession.status but is independently managed.
  - All UUIDs are used as primary keys for security (no sequential IDs exposed).
"""
from __future__ import annotations

import uuid
from typing import Optional

from django.contrib.auth import get_user_model
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Room
# ---------------------------------------------------------------------------

class RoomStatus(models.TextChoices):
    PENDING   = "pending",   _("Pending — waiting for both participants")
    ACTIVE    = "active",    _("Active — both participants present")
    IDLE      = "idle",      _("Idle — no one connected")
    CLOSED    = "closed",    _("Closed — session ended")
    SUSPENDED = "suspended", _("Suspended — under moderation review")


class Room(models.Model):
    """
    One Room per MatchSession.  Created by the rooms app when a peer accepts.

    room_id  — matches MatchSession.room_id exactly; serves as the routing key
               for channel groups and WebSocket URLs.
    session  — OneToOne back to MatchSession (null until the rooms app wires it).
    """

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room_id    = models.UUIDField(
        unique=True, db_index=True, editable=False,
        help_text=_("Mirrors MatchSession.room_id. Used as the WS channel-group key."),
    )

    # Participants — denormalised for fast presence checks.
    client     = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "rooms_as_client",
    )
    peer       = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "rooms_as_peer",
    )

    status     = models.CharField(
        max_length = 20,
        choices    = RoomStatus.choices,
        default    = RoomStatus.PENDING,
        db_index   = True,
    )

    # Lifecycle timestamps
    opened_at  = models.DateTimeField(null=True, blank=True)
    closed_at  = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Presence bitmask — written by consumer on connect/disconnect.
    client_connected = models.BooleanField(default=False)
    peer_connected   = models.BooleanField(default=False)

    # Analytics (written on close; mirrors MatchSession for denormalised queries)
    message_count            = models.PositiveIntegerField(default=0)
    session_duration_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name        = _("room")
        verbose_name_plural = _("rooms")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["room_id"]),
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["client", "status"]),
            models.Index(fields=["peer",   "status"]),
        ]

    def __str__(self) -> str:
        return f"Room {self.room_id} [{self.status}]"

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    @property
    def channel_group_name(self) -> str:
        """Django Channels group name for this room."""
        return f"room_{self.room_id}"

    @property
    def is_open(self) -> bool:
        return self.status in (RoomStatus.ACTIVE, RoomStatus.IDLE, RoomStatus.PENDING)

    def open(self) -> None:
        if self.status == RoomStatus.PENDING:
            self.status    = RoomStatus.ACTIVE
            self.opened_at = timezone.now()
            self.save(update_fields=["status", "opened_at", "updated_at"])

    def set_idle(self) -> None:
        if self.status == RoomStatus.ACTIVE:
            self.status = RoomStatus.IDLE
            self.save(update_fields=["status", "updated_at"])

    def reactivate(self) -> None:
        if self.status == RoomStatus.IDLE:
            self.status = RoomStatus.ACTIVE
            self.save(update_fields=["status", "updated_at"])

    def close(self, duration_seconds: int = 0) -> None:
        if self.status in (RoomStatus.ACTIVE, RoomStatus.IDLE, RoomStatus.PENDING):
            self.status                  = RoomStatus.CLOSED
            self.closed_at               = timezone.now()
            self.session_duration_seconds = duration_seconds
            self.message_count           = self.messages.filter(
                soft_deleted_at__isnull=True
            ).count()
            self.save(update_fields=[
                "status", "closed_at",
                "session_duration_seconds", "message_count", "updated_at",
            ])

    def update_presence(self, user: User, connected: bool) -> None:
        """Called by consumer on connect / disconnect."""
        if user.pk == self.client_id:
            self.client_connected = connected
        elif user.pk == self.peer_id:
            self.peer_connected = connected
        else:
            return

        if self.client_connected and self.peer_connected:
            self.reactivate() if self.status == RoomStatus.IDLE else None
            if self.status == RoomStatus.PENDING:
                self.open()
        elif not self.client_connected and not self.peer_connected:
            self.set_idle()

        self.save(update_fields=["client_connected", "peer_connected", "updated_at"])


# ---------------------------------------------------------------------------
# Message
# ---------------------------------------------------------------------------

class MessageType(models.TextChoices):
    TEXT   = "text",   _("Text")
    IMAGE  = "image",  _("Image")
    FILE   = "file",   _("File")
    AUDIO  = "audio",  _("Audio")
    SYSTEM = "system", _("System event")   # e.g. "Peer joined", "Session ended"
    CALL   = "call",   _("Call event")     # start / end of audio/video call


class Message(models.Model):
    """
    Persistent chat message or system event within a Room.

    Design notes
    ------------
    - content is blank for media messages; media_url / media_key carry the payload.
    - system + call messages are generated by the server, not by users.
    - Soft-delete preserves audit trail for moderation without exposing content.
    - edited_at being non-null signals the message was edited; clients show a
      grey "(edited)" badge.
    """

    id       = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room     = models.ForeignKey(
        Room,
        on_delete    = models.CASCADE,
        related_name = "messages",
    )
    sender   = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "sent_messages",
        help_text    = _("Null for server-generated system messages."),
    )

    message_type = models.CharField(
        max_length = 10,
        choices    = MessageType.choices,
        default    = MessageType.TEXT,
        db_index   = True,
    )

    # Content
    content    = models.TextField(blank=True)
    media_url  = models.URLField(blank=True)     # CDN URL for image/file/audio
    media_key  = models.CharField(max_length=512, blank=True)  # S3 key if stored in-house
    media_size = models.PositiveIntegerField(null=True, blank=True)   # bytes
    media_mime = models.CharField(max_length=100, blank=True)

    # Client-generated idempotency key — prevents duplicate sends on reconnect.
    client_id  = models.CharField(
        max_length = 36,
        blank      = True,
        db_index   = True,
        help_text  = _("UUID generated by the client; deduplicate on insert."),
    )

    # Lifecycle
    created_at      = models.DateTimeField(auto_now_add=True, db_index=True)
    edited_at       = models.DateTimeField(null=True, blank=True)
    soft_deleted_at = models.DateTimeField(null=True, blank=True)

    # ---- Delivery / read receipts are in MessageReceipt (separate model) ----

    class Meta:
        verbose_name        = _("message")
        verbose_name_plural = _("messages")
        ordering            = ["created_at"]
        indexes = [
            models.Index(fields=["room",   "created_at"]),
            models.Index(fields=["sender", "created_at"]),
            models.Index(fields=["client_id"]),
        ]
        constraints = [
            # Prevent duplicate client_id within the same room.
            models.UniqueConstraint(
                fields    = ["room", "client_id"],
                condition = models.Q(client_id__gt=""),
                name      = "unique_message_client_id_per_room",
            ),
        ]

    def __str__(self) -> str:
        snip = (self.content[:40] + "…") if len(self.content) > 40 else self.content
        return f"[{self.message_type}] {snip or '<media>'} in room {self.room_id}"

    @property
    def is_deleted(self) -> bool:
        return self.soft_deleted_at is not None

    @property
    def is_edited(self) -> bool:
        return self.edited_at is not None

    def soft_delete(self) -> None:
        self.soft_deleted_at = timezone.now()
        self.content  = ""
        self.media_url = ""
        self.save(update_fields=["soft_deleted_at", "content", "media_url"])

    def edit(self, new_content: str) -> None:
        self.content   = new_content
        self.edited_at = timezone.now()
        self.save(update_fields=["content", "edited_at"])


# ---------------------------------------------------------------------------
# MessageReceipt  —  delivery + read tracking ("ticks")
# ---------------------------------------------------------------------------

class ReceiptStatus(models.TextChoices):
    SENT      = "sent",      _("Sent to server")            # 1 grey tick
    DELIVERED = "delivered", _("Delivered to device")       # 2 grey ticks
    READ      = "read",      _("Read by recipient")         # 2 blue ticks


class MessageReceipt(models.Model):
    """
    Per-user receipt for each message (the "ticks" system).

    One receipt row per (message, user) pair.  Created automatically when
    a message is sent:
      - Sender's receipt starts at SENT.
      - Recipient's receipt starts at SENT, upgrades to DELIVERED when
        the WebSocket consumer confirms the fan-out, then READ when the
        client sends a read-receipt event.

    We store receipts for both sender AND recipient so the sender can see
    their own delivery confirmation without a join.
    """

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message    = models.ForeignKey(
        Message,
        on_delete    = models.CASCADE,
        related_name = "receipts",
    )
    user       = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "message_receipts",
    )
    status     = models.CharField(
        max_length = 15,
        choices    = ReceiptStatus.choices,
        default    = ReceiptStatus.SENT,
        db_index   = True,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("message receipt")
        verbose_name_plural = _("message receipts")
        unique_together     = [("message", "user")]
        indexes = [
            models.Index(fields=["message", "status"]),
            models.Index(fields=["user",    "status"]),
        ]

    def __str__(self) -> str:
        return f"Receipt({self.message_id}, {self.user_id}) = {self.status}"

    # ------------------------------------------------------------------
    # Upgrade helpers (idempotent)
    # ------------------------------------------------------------------

    def mark_delivered(self) -> None:
        if self.status == ReceiptStatus.SENT:
            self.status = ReceiptStatus.DELIVERED
            self.save(update_fields=["status", "updated_at"])

    def mark_read(self) -> None:
        if self.status != ReceiptStatus.READ:
            self.status = ReceiptStatus.READ
            self.save(update_fields=["status", "updated_at"])


# ---------------------------------------------------------------------------
# TypingEvent  —  ephemeral, stored only for debug / admin visibility
# ---------------------------------------------------------------------------

class TypingEvent(models.Model):
    """
    Records the last typing-indicator timestamp per (room, user).

    In production the typing state is managed in the channel layer cache
    (Redis) for sub-second performance.  This table is updated lazily for
    audit/debug purposes — it is NOT the authoritative source of truth
    for real-time typing indicators.

    Clients should rely on WebSocket events, NOT polling this table.
    """

    room        = models.ForeignKey(
        Room,
        on_delete    = models.CASCADE,
        related_name = "typing_events",
    )
    user        = models.ForeignKey(
        User,
        on_delete    = models.CASCADE,
        related_name = "typing_events",
    )
    started_at  = models.DateTimeField(default=timezone.now)
    stopped_at  = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name        = _("typing event")
        verbose_name_plural = _("typing events")
        unique_together     = [("room", "user")]
        ordering            = ["-started_at"]

    def __str__(self) -> str:
        state = "typing" if not self.stopped_at else "stopped"
        return f"{self.user_id} is {state} in room {self.room_id}"


# ---------------------------------------------------------------------------
# CallSession  —  WebRTC audio / video call within a room
# ---------------------------------------------------------------------------

class CallType(models.TextChoices):
    AUDIO = "audio", _("Audio call")
    VIDEO = "video", _("Video call")


class CallStatus(models.TextChoices):
    RINGING   = "ringing",   _("Ringing")
    ACTIVE    = "active",    _("Active")
    ENDED     = "ended",     _("Ended")
    MISSED    = "missed",    _("Missed")
    DECLINED  = "declined",  _("Declined")
    FAILED    = "failed",    _("Failed")


class CallSession(models.Model):
    """
    Tracks a WebRTC audio/video call inside a chat room.

    One Room may have multiple sequential CallSessions (e.g. peer calls back
    after being disconnected).  Signals (SDP, ICE) are stored in CallSignal.
    """

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    room        = models.ForeignKey(
        Room,
        on_delete    = models.CASCADE,
        related_name = "calls",
    )
    initiator   = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "initiated_calls",
    )
    call_type   = models.CharField(
        max_length = 10,
        choices    = CallType.choices,
        default    = CallType.AUDIO,
    )
    status      = models.CharField(
        max_length = 15,
        choices    = CallStatus.choices,
        default    = CallStatus.RINGING,
        db_index   = True,
    )
    started_at  = models.DateTimeField(null=True, blank=True)
    ended_at    = models.DateTimeField(null=True, blank=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = _("call session")
        verbose_name_plural = _("call sessions")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["room", "status"]),
        ]

    def __str__(self) -> str:
        return f"Call {self.pk} [{self.call_type}] [{self.status}] in room {self.room_id}"

    @property
    def duration_seconds(self) -> int:
        if self.started_at and self.ended_at:
            return int((self.ended_at - self.started_at).total_seconds())
        return 0

    def answer(self) -> None:
        self.status     = CallStatus.ACTIVE
        self.started_at = timezone.now()
        self.save(update_fields=["status", "started_at"])

    def end(self) -> None:
        if self.status == CallStatus.ACTIVE:
            self.status   = CallStatus.ENDED
            self.ended_at = timezone.now()
        elif self.status == CallStatus.RINGING:
            self.status   = CallStatus.MISSED
            self.ended_at = timezone.now()
        self.save(update_fields=["status", "ended_at"])

    def decline(self) -> None:
        self.status   = CallStatus.DECLINED
        self.ended_at = timezone.now()
        self.save(update_fields=["status", "ended_at"])


# ---------------------------------------------------------------------------
# CallSignal  —  WebRTC SDP + ICE negotiation payloads
# ---------------------------------------------------------------------------

class SignalType(models.TextChoices):
    OFFER     = "offer",     _("SDP Offer")
    ANSWER    = "answer",    _("SDP Answer")
    ICE       = "ice",       _("ICE Candidate")
    RECONNECT = "reconnect", _("Reconnect request")


class CallSignal(models.Model):
    """
    Stores WebRTC signaling payloads so late-joiners and reconnects can
    replay the negotiation without requiring a persistent WebSocket relay.

    Signals are ordered by created_at; consumers replay them in order when
    the remote peer reconnects mid-negotiation.

    Retention: signals older than 24 hours are safe to purge.
    """

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    call        = models.ForeignKey(
        CallSession,
        on_delete    = models.CASCADE,
        related_name = "signals",
    )
    sender      = models.ForeignKey(
        User,
        on_delete    = models.SET_NULL,
        null         = True,
        related_name = "sent_signals",
    )
    signal_type = models.CharField(
        max_length = 15,
        choices    = SignalType.choices,
        db_index   = True,
    )
    payload     = models.JSONField(
        help_text=_("Raw SDP or ICE candidate JSON."),
    )
    created_at  = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name        = _("call signal")
        verbose_name_plural = _("call signals")
        ordering            = ["created_at"]
        indexes = [
            models.Index(fields=["call", "signal_type", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"Signal({self.signal_type}) for call {self.call_id} by {self.sender_id}"