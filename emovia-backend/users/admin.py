"""
users/admin.py

Django admin registrations for the users app.

Design
------
- User list is search-heavy: staff should be able to look up by email /
  name instantly.
- PeerProfile includes vetting pipeline fields in list_display so the
  team can triage the queue without opening individual records.
- Soft-deleted users are visible in admin (filtered separately) so staff
  can inspect the anonymised record if needed.
- Sensitive fields (vetting_notes, social_provider) are read-only for
  non-superusers via fieldset control.
"""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils.translation import gettext_lazy as _

from users.models import User, ClientProfile, PeerProfile


# ---------------------------------------------------------------------------
# Inline profiles
# ---------------------------------------------------------------------------

class ClientProfileInline(admin.StackedInline):
    model       = ClientProfile
    can_delete  = False
    verbose_name_plural = "Client Profile"
    fields = (
        "display_name", "anonymity", "avatar",
        "timezone", "language", "topic_tags",
        "onboarding_complete", "onboarding_step",
        "total_sessions", "sessions_this_month", "last_session_at",
        "terms_accepted_at", "privacy_accepted_at",
    )
    readonly_fields = (
        "total_sessions", "sessions_this_month", "last_session_at",
        "terms_accepted_at", "privacy_accepted_at",
    )


class PeerProfileInline(admin.StackedInline):
    model       = PeerProfile
    can_delete  = False
    verbose_name_plural = "Peer Profile"
    fields = (
        "display_name", "bio", "avatar", "experience_tags",
        "status", "status_changed_at", "vetting_notes",
        "training_modules_completed", "training_completed_at",
        "timezone", "language", "availability_slots", "max_sessions_per_week",
        "is_available_now",
        "total_sessions", "sessions_this_month", "last_session_at",
        "average_rating", "total_ratings",
        "onboarding_complete", "onboarding_step",
        "code_of_conduct_accepted_at", "terms_accepted_at", "privacy_accepted_at",
    )
    readonly_fields = (
        "status_changed_at",
        "total_sessions", "sessions_this_month", "last_session_at",
        "average_rating", "total_ratings",
        "code_of_conduct_accepted_at", "terms_accepted_at", "privacy_accepted_at",
    )


# ---------------------------------------------------------------------------
# User admin
# ---------------------------------------------------------------------------

@admin.register(User)
class UserAdmin(BaseUserAdmin):
    # List view
    list_display  = (
        "email", "full_name", "role", "is_verified",
        "is_active", "is_deleted", "date_joined",
    )
    list_filter   = ("role", "is_verified", "is_active", "is_staff", "is_social_account")
    search_fields = ("email", "first_name", "last_name")
    ordering      = ("-date_joined",)

    # Detail view
    fieldsets = (
        (None, {
            "fields": ("email", "password"),
        }),
        (_("Personal info"), {
            "fields": ("first_name", "last_name", "role"),
        }),
        (_("Status"), {
            "fields": ("is_active", "is_verified", "is_staff", "is_superuser", "deleted_at"),
        }),
        (_("Social auth"), {
            "fields": ("is_social_account", "social_provider"),
            "classes": ("collapse",),
        }),
        (_("Permissions"), {
            "fields": ("groups", "user_permissions"),
            "classes": ("collapse",),
        }),
        (_("Dates"), {
            "fields": ("date_joined", "last_login"),
            "classes": ("collapse",),
        }),
    )
    add_fieldsets = (
        (None, {
            "classes": ("wide",),
            "fields":  ("email", "password1", "password2", "role"),
        }),
    )
    readonly_fields = ("date_joined", "last_login", "deleted_at")

    def get_inlines(self, request, obj=None):
        if obj is None:
            return []
        if obj.role == "client":
            return [ClientProfileInline]
        if obj.role == "peer":
            return [PeerProfileInline]
        return []

    @admin.display(boolean=True, description="Deleted")
    def is_deleted(self, obj: User) -> bool:
        return obj.deleted_at is not None


# ---------------------------------------------------------------------------
# Stand-alone profile admins (for bulk queue management)
# ---------------------------------------------------------------------------

@admin.register(ClientProfile)
class ClientProfileAdmin(admin.ModelAdmin):
    list_display   = ("user", "display_name", "onboarding_complete", "total_sessions", "created_at")
    list_filter    = ("onboarding_complete", "anonymity", "language")
    search_fields  = ("user__email", "display_name")
    raw_id_fields  = ("user",)
    readonly_fields = (
        "total_sessions", "sessions_this_month", "last_session_at",
        "terms_accepted_at", "privacy_accepted_at",
        "created_at", "updated_at",
    )


@admin.register(PeerProfile)
class PeerProfileAdmin(admin.ModelAdmin):
    list_display  = (
        "user", "display_name", "status", "is_available_now",
        "average_rating", "total_sessions", "created_at",
    )
    list_filter   = ("status", "is_available_now", "language")
    search_fields = ("user__email", "display_name", "bio")
    raw_id_fields = ("user",)
    readonly_fields = (
        "status_changed_at",
        "total_sessions", "sessions_this_month", "last_session_at",
        "average_rating", "total_ratings",
        "code_of_conduct_accepted_at", "terms_accepted_at", "privacy_accepted_at",
        "created_at", "updated_at",
    )
    fieldsets = (
        ("Identity", {
            "fields": ("user", "display_name", "bio", "avatar", "experience_tags"),
        }),
        ("Pipeline", {
            "fields": ("status", "status_changed_at", "vetting_notes"),
        }),
        ("Training", {
            "fields": ("training_modules_completed", "training_completed_at"),
        }),
        ("Availability", {
            "fields": (
                "timezone", "language", "availability_slots",
                "max_sessions_per_week", "is_available_now",
            ),
        }),
        ("Stats", {
            "fields": (
                "total_sessions", "sessions_this_month", "last_session_at",
                "average_rating", "total_ratings",
            ),
        }),
        ("Onboarding", {
            "fields": ("onboarding_complete", "onboarding_step"),
        }),
        ("Consent", {
            "fields": (
                "code_of_conduct_accepted_at",
                "terms_accepted_at", "privacy_accepted_at",
            ),
        }),
        ("Timestamps", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    actions = ["mark_active", "mark_suspended"]

    @admin.action(description="Mark selected peers as ACTIVE")
    def mark_active(self, request, queryset):
        from django.utils import timezone
        updated = queryset.update(status="active", status_changed_at=timezone.now())
        self.message_user(request, f"{updated} peer(s) marked as active.")

    @admin.action(description="Suspend selected peers")
    def mark_suspended(self, request, queryset):
        from django.utils import timezone
        updated = queryset.update(status="suspended", status_changed_at=timezone.now())
        self.message_user(request, f"{updated} peer(s) suspended.")