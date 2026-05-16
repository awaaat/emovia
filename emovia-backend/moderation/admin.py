"""
moderation/admin.py

Django admin configuration for the moderation app.

Design principles:
    - Most models are read‑only in admin (to preserve audit integrity).
    - Custom actions for resolving reports/flags, issuing bans, etc.
    - Inline display of related actions.
    - Search/filter by user, status, severity.
"""

from django.contrib import admin
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.urls import reverse
from django.db.models import Count

from moderation.models import (
    ContentReport,
    ModerationFlag,
    UserModerationHistory,
    BlockedContentHash,
    ModerationActionLog,
    ModerationRule,
    ReportStatus,
    FlagSeverity,
    ModerationActionType,
)


# ---------------------------------------------------------------------------
# Base admin classes
# ---------------------------------------------------------------------------

class ReadOnlyAdmin(admin.ModelAdmin):
    """Base class for read‑only models."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ModerationBaseAdmin(admin.ModelAdmin):
    """Base with common list filters and search fields."""
    list_per_page = 50
    date_hierarchy = "created_at"


# ---------------------------------------------------------------------------
# ContentReport Admin
# ---------------------------------------------------------------------------

@admin.register(ContentReport)
class ContentReportAdmin(ModerationBaseAdmin):
    list_display = [
        "id", "category", "reporter_link", "reported_user_link",
        "status", "created_at", "reviewed_by_link", "action_buttons"
    ]
    list_filter = ["category", "status", "created_at"]
    search_fields = [
        "reporter__email", "reporter__first_name", "reporter__last_name",
        "reported_user__email", "reported_user__first_name", "reported_user__last_name",
        "snippet", "description"
    ]
    readonly_fields = [
        "id", "reporter", "reported_user", "reported_message_id", "reported_session_id",
        "category", "description", "snippet", "duplicate_hash", "created_at", "updated_at",
        "reviewed_by", "reviewed_at", "resolution_note"
    ]
    actions = ["mark_pending", "mark_in_review", "mark_resolved", "mark_dismissed", "escalate_selected"]

    def reporter_link(self, obj):
        if obj.reporter:
            url = reverse("admin:users_user_change", args=[obj.reporter.pk])
            return format_html('<a href="{}">{}</a>', url, obj.reporter.email)
        return "—"
    reporter_link.short_description = _("Reporter")
    reporter_link.admin_order_field = "reporter__email"

    def reported_user_link(self, obj):
        if obj.reported_user:
            url = reverse("admin:users_user_change", args=[obj.reported_user.pk])
            return format_html('<a href="{}">{}</a>', url, obj.reported_user.email)
        return "—"
    reported_user_link.short_description = _("Reported User")
    reported_user_link.admin_order_field = "reported_user__email"

    def reviewed_by_link(self, obj):
        if obj.reviewed_by:
            url = reverse("admin:users_user_change", args=[obj.reviewed_by.pk])
            return format_html('<a href="{}">{}</a>', url, obj.reviewed_by.email)
        return "—"
    reviewed_by_link.short_description = _("Reviewed By")

    def action_buttons(self, obj):
        if obj.status == ReportStatus.PENDING:
            return format_html(
                '<a class="button" href="{}">Resolve</a>',
                reverse("admin:moderation_contentreport_resolve", args=[obj.pk])
            )
        return "—"
    action_buttons.short_description = _("Actions")

    def mark_pending(self, request, queryset):
        updated = queryset.update(status=ReportStatus.PENDING, reviewed_by=None, reviewed_at=None)
        self.message_user(request, f"{updated} report(s) marked as pending.")
    mark_pending.short_description = _("Mark selected reports as PENDING")

    def mark_in_review(self, request, queryset):
        updated = queryset.update(status=ReportStatus.IN_REVIEW)
        self.message_user(request, f"{updated} report(s) marked as in review.")
    mark_in_review.short_description = _("Mark selected reports as IN REVIEW")

    def mark_resolved(self, request, queryset):
        updated = queryset.update(status=ReportStatus.RESOLVED, reviewed_by=request.user, reviewed_at=timezone.now())
        self.message_user(request, f"{updated} report(s) marked as resolved.")
    mark_resolved.short_description = _("Mark selected reports as RESOLVED")

    def mark_dismissed(self, request, queryset):
        updated = queryset.update(status=ReportStatus.DISMISSED, reviewed_by=request.user, reviewed_at=timezone.now())
        self.message_user(request, f"{updated} report(s) dismissed.")
    mark_dismissed.short_description = _("Dismiss selected reports")

    def escalate_selected(self, request, queryset):
        updated = queryset.update(status=ReportStatus.ESCALATED, reviewed_by=request.user, reviewed_at=timezone.now())
        self.message_user(request, f"{updated} report(s) escalated.")
    escalate_selected.short_description = _("Escalate selected reports")


# ---------------------------------------------------------------------------
# ModerationFlag Admin
# ---------------------------------------------------------------------------

@admin.register(ModerationFlag)
class ModerationFlagAdmin(ModerationBaseAdmin):
    list_display = [
        "id", "source", "severity", "user_link", "rule_name",
        "auto_hidden", "resolved", "created_at"
    ]
    list_filter = ["source", "severity", "auto_hidden", "resolved", "created_at"]
    search_fields = ["user__email", "rule_name", "matched_terms"]
    readonly_fields = [
        "id", "source", "severity", "user", "message_id", "session_id",
        "rule_name", "confidence", "matched_terms", "metadata", "auto_hidden",
        "auto_notified_moderator", "resolved", "resolved_by", "resolved_at", "created_at"
    ]
    actions = ["mark_resolved", "mark_unresolved"]

    def user_link(self, obj):
        if obj.user:
            url = reverse("admin:users_user_change", args=[obj.user.pk])
            return format_html('<a href="{}">{}</a>', url, obj.user.email)
        return "—"
    user_link.short_description = _("User")
    user_link.admin_order_field = "user__email"

    def mark_resolved(self, request, queryset):
        from django.utils import timezone
        updated = queryset.update(resolved=True, resolved_by=request.user, resolved_at=timezone.now())
        self.message_user(request, f"{updated} flag(s) marked as resolved.")
    mark_resolved.short_description = _("Mark selected flags as RESOLVED")

    def mark_unresolved(self, request, queryset):
        updated = queryset.update(resolved=False, resolved_by=None, resolved_at=None)
        self.message_user(request, f"{updated} flag(s) marked as unresolved.")
    mark_unresolved.short_description = _("Mark selected flags as UNRESOLVED")


# ---------------------------------------------------------------------------
# UserModerationHistory Admin
# ---------------------------------------------------------------------------

@admin.register(UserModerationHistory)
class UserModerationHistoryAdmin(ModerationBaseAdmin):
    date_hierarchy = None
    list_display = [
        "id", "user_link", "action_type", "reason_code", "duration_days",
        "expires_at", "is_active", "issued_by_link", "issued_at"
    ]
    list_filter = ["action_type", "reason_code", "issued_at"]
    search_fields = ["user__email", "reason_text", "issued_by__email"]
    readonly_fields = [
        "id", "user", "action_type", "reason_code", "reason_text", "duration_days",
        "expires_at", "related_report", "related_flag", "issued_by", "issued_at",
        "appeal_requested", "appeal_requested_at", "appeal_reason", "appeal_resolved",
        "appeal_resolved_at", "appeal_decision", "appeal_resolved_by"
    ]
    list_select_related = ["user", "issued_by"]
    actions = ["extend_ban", "lift_ban", "extend_mute", "lift_mute"]

    def user_link(self, obj):
        url = reverse("admin:users_user_change", args=[obj.user.pk])
        return format_html('<a href="{}">{}</a>', url, obj.user.email)
    user_link.short_description = _("User")
    user_link.admin_order_field = "user__email"

    def issued_by_link(self, obj):
        if obj.issued_by:
            url = reverse("admin:users_user_change", args=[obj.issued_by.pk])
            return format_html('<a href="{}">{}</a>', url, obj.issued_by.email)
        return "—"
    issued_by_link.short_description = _("Issued By")
    issued_by_link.admin_order_field = "issued_by__email"

    def is_active(self, obj):
        return obj.is_active
    is_active.boolean = True
    is_active.short_description = _("Active")

    def extend_ban(self, request, queryset):
        from django.utils import timezone
        import datetime
        for obj in queryset:
            if obj.action_type == ModerationActionType.BAN and obj.expires_at:
                obj.expires_at += datetime.timedelta(days=7)
                obj.save(update_fields=["expires_at"])
        self.message_user(request, f"Extended bans for {queryset.count()} user(s) by 7 days.")
    extend_ban.short_description = _("Extend selected bans by 7 days")

    def lift_ban(self, request, queryset):
        from django.utils import timezone
        updated = queryset.filter(action_type=ModerationActionType.BAN).update(expires_at=timezone.now())
        self.message_user(request, f"Lifted bans for {updated} user(s).")
    lift_ban.short_description = _("Lift selected bans (set expiry to now)")

    def extend_mute(self, request, queryset):
        from django.utils import timezone
        import datetime
        for obj in queryset:
            if obj.action_type == ModerationActionType.MUTE and obj.expires_at:
                obj.expires_at += datetime.timedelta(days=3)
                obj.save(update_fields=["expires_at"])
        self.message_user(request, f"Extended mutes for {queryset.count()} user(s) by 3 days.")
    extend_mute.short_description = _("Extend selected mutes by 3 days")

    def lift_mute(self, request, queryset):
        from django.utils import timezone
        updated = queryset.filter(action_type=ModerationActionType.MUTE).update(expires_at=timezone.now())
        self.message_user(request, f"Lifted mutes for {updated} user(s).")
    lift_mute.short_description = _("Lift selected mutes (set expiry to now)")


# ---------------------------------------------------------------------------
# BlockedContentHash Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(BlockedContentHash)
class BlockedContentHashAdmin(ReadOnlyAdmin):
    list_display = ["id", "hash_preview", "content_type", "added_by_link", "added_at", "expires_at", "reason"]
    list_filter = ["content_type", "added_at"]
    search_fields = ["hash_hex", "reason", "added_by__email"]
    readonly_fields = ["id", "hash_hex", "salt", "content_type", "added_by", "added_at", "expires_at", "reason"]

    def hash_preview(self, obj):
        return obj.hash_hex[:16] + "…"
    hash_preview.short_description = _("Hash (preview)")

    def added_by_link(self, obj):
        if obj.added_by:
            url = reverse("admin:users_user_change", args=[obj.added_by.pk])
            return format_html('<a href="{}">{}</a>', url, obj.added_by.email)
        return "—"
    added_by_link.short_description = _("Added By")


# ---------------------------------------------------------------------------
# ModerationActionLog Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(ModerationActionLog)
class ModerationActionLogAdmin(ReadOnlyAdmin):
    list_display = ["id", "action", "actor_type", "actor_link", "target_user_link", "source", "created_at"]
    list_filter = ["action", "actor_type", "created_at"]
    search_fields = ["actor__email", "target_user__email", "source", "details"]
    readonly_fields = [f.name for f in ModerationActionLog._meta.fields]
    date_hierarchy = "created_at"

    def actor_link(self, obj):
        if obj.actor:
            url = reverse("admin:users_user_change", args=[obj.actor.pk])
            return format_html('<a href="{}">{}</a>', url, obj.actor.email)
        return obj.actor_type or "system"
    actor_link.short_description = _("Actor")
    actor_link.admin_order_field = "actor__email"

    def target_user_link(self, obj):
        if obj.target_user:
            url = reverse("admin:users_user_change", args=[obj.target_user.pk])
            return format_html('<a href="{}">{}</a>', url, obj.target_user.email)
        return "—"
    target_user_link.short_description = _("Target User")
    target_user_link.admin_order_field = "target_user__email"


# ---------------------------------------------------------------------------
# ModerationRule Admin (editable)
# ---------------------------------------------------------------------------

@admin.register(ModerationRule)
class ModerationRuleAdmin(admin.ModelAdmin):
    list_display = ["name", "trigger_type", "action_type", "priority", "is_active"]
    list_filter = ["trigger_type", "action_type", "is_active"]
    search_fields = ["name", "trigger_config"]
    list_editable = ["priority", "is_active"]
    fieldsets = (
        ("Identity", {"fields": ("name", "is_active")}),
        ("Trigger", {"fields": ("trigger_type", "trigger_config")}),
        ("Action", {"fields": ("action_type", "action_duration_days")}),
        ("Metadata", {"fields": ("priority", "created_at", "updated_at")}),
    )
    readonly_fields = ["created_at", "updated_at"]


# ---------------------------------------------------------------------------
# Custom admin site header
# ---------------------------------------------------------------------------

admin.site.site_header = _("Emovia Moderation Admin")
admin.site.site_title = _("Moderation Admin")
admin.site.index_title = _("Moderation & Safety Administration")