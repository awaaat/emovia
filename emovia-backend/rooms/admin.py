"""
rooms/admin.py

Django admin for the rooms app.

Designed for moderation and support workflows:
  - Room list shows key lifecycle info at a glance.
  - Message list supports searching by room + content for moderation.
  - Soft-deleted messages are highlighted.
  - Call sessions are accessible inline from the Room.
"""
from django.contrib import admin
from django.utils.html import format_html

from rooms.models import Room, Message, MessageReceipt, TypingEvent, CallSession, CallSignal


# ---------------------------------------------------------------------------
# Inlines
# ---------------------------------------------------------------------------

class MessageInline(admin.TabularInline):
    model          = Message
    extra          = 0
    max_num        = 20
    can_delete     = False
    readonly_fields = (
        "id", "sender", "message_type", "content_preview",
        "is_deleted", "is_edited", "created_at",
    )
    fields         = readonly_fields
    ordering       = ("-created_at",)

    @admin.display(description="Content")
    def content_preview(self, obj: Message) -> str:
        if obj.is_deleted:
            return format_html('<span style="color:#aaa;">[deleted]</span>')
        snip = (obj.content[:60] + "…") if len(obj.content) > 60 else obj.content
        return snip or format_html('<em>[media: {}]</em>', obj.media_mime or "unknown")


class CallInline(admin.TabularInline):
    model           = CallSession
    extra           = 0
    can_delete      = False
    readonly_fields = ("id", "initiator", "call_type", "status", "started_at", "ended_at", "duration_seconds")
    fields          = readonly_fields


# ---------------------------------------------------------------------------
# Room
# ---------------------------------------------------------------------------

@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display   = (
        "room_id_short", "client_email", "peer_email",
        "status", "client_connected", "peer_connected",
        "message_count", "duration_display", "created_at",
    )
    list_filter    = ("status",)
    search_fields  = ("room_id", "client__email", "peer__email")
    readonly_fields = (
        "id", "room_id", "client", "peer",
        "opened_at", "closed_at", "created_at", "updated_at",
        "message_count", "session_duration_seconds",
    )
    inlines        = [MessageInline, CallInline]
    ordering       = ("-created_at",)

    @admin.display(description="Room")
    def room_id_short(self, obj: Room) -> str:
        return str(obj.room_id)[:8] + "…"

    @admin.display(description="Client")
    def client_email(self, obj: Room) -> str:
        return obj.client.email if obj.client else "—"

    @admin.display(description="Peer")
    def peer_email(self, obj: Room) -> str:
        return obj.peer.email if obj.peer else "—"

    @admin.display(description="Duration")
    def duration_display(self, obj: Room) -> str:
        s = obj.session_duration_seconds
        if not s:
            return "—"
        m, sec = divmod(s, 60)
        return f"{m}m {sec}s"


# ---------------------------------------------------------------------------
# Message
# ---------------------------------------------------------------------------

@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display   = (
        "id_short", "room_short", "sender_email",
        "message_type", "content_preview", "is_deleted", "created_at",
    )
    list_filter    = ("message_type",)
    search_fields  = ("id", "room__room_id", "sender__email", "content")
    readonly_fields = (
        "id", "room", "sender", "message_type",
        "content", "media_url", "media_key", "media_mime", "media_size",
        "client_id", "created_at", "edited_at", "soft_deleted_at",
    )
    ordering       = ("-created_at",)

    actions = ["soft_delete_selected"]

    @admin.display(description="ID")
    def id_short(self, obj: Message) -> str:
        return str(obj.id)[:8] + "…"

    @admin.display(description="Room")
    def room_short(self, obj: Message) -> str:
        return str(obj.room.room_id)[:8] + "…"

    @admin.display(description="Sender")
    def sender_email(self, obj: Message) -> str:
        return obj.sender.email if obj.sender else "[system]"

    @admin.display(description="Content")
    def content_preview(self, obj: Message) -> str:
        if obj.is_deleted:
            return format_html('<span style="color:#aaa;">[deleted]</span>')
        snip = (obj.content[:60] + "…") if len(obj.content) > 60 else obj.content
        return snip or f"[{obj.media_mime or 'media'}]"

    @admin.action(description="Soft-delete selected messages")
    def soft_delete_selected(self, request, queryset):
        count = 0
        for msg in queryset:
            if not msg.is_deleted:
                msg.soft_delete()
                count += 1
        self.message_user(request, f"{count} message(s) soft-deleted.")


# ---------------------------------------------------------------------------
# CallSession
# ---------------------------------------------------------------------------

@admin.register(CallSession)
class CallSessionAdmin(admin.ModelAdmin):
    list_display   = ("id", "room_short", "call_type", "status", "duration_display", "created_at")
    list_filter    = ("status", "call_type")
    search_fields  = ("id", "room__room_id")
    readonly_fields = ("id", "room", "initiator", "call_type", "status", "started_at", "ended_at", "created_at")

    @admin.display(description="Room")
    def room_short(self, obj: CallSession) -> str:
        return str(obj.room.room_id)[:8] + "…"

    @admin.display(description="Duration")
    def duration_display(self, obj: CallSession) -> str:
        s = obj.duration_seconds
        if not s:
            return "—"
        m, sec = divmod(s, 60)
        return f"{m}m {sec}s"