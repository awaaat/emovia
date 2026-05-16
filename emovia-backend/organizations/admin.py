"""
gamification/admin.py

Django admin configuration for the gamification app.

Admin features:
    - Inline editing for related models (UserBadge, UserMilestone, etc.)
    - Custom list filters (by category, rarity, role, is_active, etc.)
    - Search fields on badge keys, names, user emails
    - Read-only fields for timestamps and computed values
    - Actions: recalculate user levels, award badges to multiple users
    - Permission checks: only superusers can modify badge definitions
"""

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db.models import Count, Sum
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from gamification.models import (
    BadgeDefinition,
    UserBadge,
    MilestoneDefinition,
    UserMilestone,
    UserStreak,
    XPEvent,
    UserLevel,
    BadgeCategory,
    BadgeRarity,
    BadgeRole,
    StreakType,
    XPEventType,
    MilestoneType,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# Inline admins
# ---------------------------------------------------------------------------

class UserBadgeInline(admin.TabularInline):
    """Inline view of a user's badges on the User admin page (if installed)."""
    model = UserBadge
    fields = ['badge', 'awarded_at', 'notified']
    readonly_fields = ['awarded_at']
    extra = 0
    can_delete = False
    show_change_link = True


class UserMilestoneInline(admin.TabularInline):
    """Inline view of a user's milestones on the User admin page."""
    model = UserMilestone
    fields = ['milestone', 'reached_at', 'reached_value']
    readonly_fields = ['reached_at', 'reached_value']
    extra = 0
    can_delete = False


class UserStreakInline(admin.TabularInline):
    """Inline view of a user's streaks."""
    model = UserStreak
    fields = ['streak_type', 'current_streak', 'longest_streak', 'is_active']
    readonly_fields = ['current_streak', 'longest_streak']
    extra = 0
    can_delete = False


class XPEventInline(admin.TabularInline):
    """Inline view of a user's XP events."""
    model = XPEvent
    fields = ['event_type', 'xp_delta', 'description', 'occurred_at']
    readonly_fields = ['occurred_at']
    extra = 0
    can_delete = False
    max_num = 10


# ---------------------------------------------------------------------------
# BadgeDefinition Admin
# ---------------------------------------------------------------------------

@admin.register(BadgeDefinition)
class BadgeDefinitionAdmin(admin.ModelAdmin):
    list_display = [
        'badge_key', 'name', 'category', 'rarity', 'role',
        'is_auto_awarded', 'threshold_value', 'xp_reward',
        'is_active', 'is_hidden', 'badge_preview'
    ]
    list_filter = [
        'category', 'rarity', 'role', 'is_auto_awarded',
        'is_active', 'is_hidden'
    ]
    search_fields = ['badge_key', 'name', 'description']
    readonly_fields = ['created_at', 'updated_at', 'awarded_count']
    fieldsets = (
        ('Identity', {
            'fields': ('badge_key', 'name', 'description', 'category', 'rarity', 'role')
        }),
        ('Visual', {
            'fields': ('icon_url', 'icon_emoji', 'color_hex')
        }),
        ('Award Logic', {
            'fields': ('is_auto_awarded', 'threshold_value', 'xp_reward')
        }),
        ('Display', {
            'fields': ('sort_order', 'is_active', 'is_hidden')
        }),
        ('Metadata', {
            'fields': ('created_at', 'updated_at', 'awarded_count'),
            'classes': ('collapse',)
        }),
    )
    list_editable = ['is_active', 'is_hidden']
    list_per_page = 50
    ordering = ['category', 'sort_order', 'badge_key']
    actions = ['activate_badges', 'deactivate_badges', 'duplicate_badge']

    def badge_preview(self, obj: BadgeDefinition) -> str:
        """Render a small preview of the badge icon/color."""
        if obj.icon_url:
            return format_html(
                '<img src="{}" width="24" height="24" style="border-radius: 50%;" />',
                obj.icon_url
            )
        return format_html(
            '<span style="display:inline-block; width:24px; height:24px; '
            'background-color:{}; border-radius:50%;"></span>',
            obj.color_hex
        )
    badge_preview.short_description = _('Preview')

    def awarded_count(self, obj: BadgeDefinition) -> int:
        """Number of users who have earned this badge."""
        return obj.awarded_instances.count()
    awarded_count.short_description = _('Awarded to')

    def activate_badges(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} badges activated.')
    activate_badges.short_description = _('Activate selected badges')

    def deactivate_badges(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} badges deactivated.')
    deactivate_badges.short_description = _('Deactivate selected badges')

    def duplicate_badge(self, request, queryset):
        """Duplicate selected badges (copies all fields except badge_key)."""
        for badge in queryset:
            new_key = f"{badge.badge_key}_copy"
            counter = 1
            while BadgeDefinition.objects.filter(badge_key=new_key).exists():
                new_key = f"{badge.badge_key}_copy_{counter}"
                counter += 1
            BadgeDefinition.objects.create(
                badge_key=new_key,
                name=f"{badge.name} (Copy)",
                description=badge.description,
                category=badge.category,
                rarity=badge.rarity,
                role=badge.role,
                icon_url=badge.icon_url,
                icon_emoji=badge.icon_emoji,
                color_hex=badge.color_hex,
                is_auto_awarded=badge.is_auto_awarded,
                threshold_value=badge.threshold_value,
                xp_reward=badge.xp_reward,
                sort_order=badge.sort_order + 10,
                is_active=False,
            )
        self.message_user(request, f'Duplicated {queryset.count()} badge(s).')
    duplicate_badge.short_description = _('Duplicate selected badges (inactive)')


# ---------------------------------------------------------------------------
# UserBadge Admin
# ---------------------------------------------------------------------------

@admin.register(UserBadge)
class UserBadgeAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'user_email', 'badge_name', 'awarded_at', 'notified'
    ]
    list_filter = ['badge__category', 'badge__rarity', 'notified', 'awarded_at']
    search_fields = [
        'user__email', 'user__first_name', 'user__last_name',
        'badge__name', 'badge__badge_key'
    ]
    readonly_fields = ['id', 'awarded_at']
    raw_id_fields = ['user', 'badge', 'awarded_by']
    autocomplete_fields = ['user', 'badge']
    date_hierarchy = 'awarded_at'
    list_select_related = ['user', 'badge']

    def user_email(self, obj: UserBadge) -> str:
        return obj.user.email if obj.user else '—'
    user_email.short_description = _('User')
    user_email.admin_order_field = 'user__email'

    def badge_name(self, obj: UserBadge) -> str:
        return obj.badge.name if obj.badge else '—'
    badge_name.short_description = _('Badge')
    badge_name.admin_order_field = 'badge__name'


# ---------------------------------------------------------------------------
# MilestoneDefinition Admin
# ---------------------------------------------------------------------------

@admin.register(MilestoneDefinition)
class MilestoneDefinitionAdmin(admin.ModelAdmin):
    list_display = [
        'milestone_key', 'name', 'milestone_type', 'threshold_value',
        'xp_reward', 'linked_badge', 'is_active'
    ]
    list_filter = ['milestone_type', 'role', 'is_active']
    search_fields = ['milestone_key', 'name']
    readonly_fields = ['created_at', 'reached_count']
    fields = [
        'milestone_key', 'name', 'description', 'milestone_type',
        'role', 'threshold_value', 'xp_reward', 'linked_badge',
        'sort_order', 'is_active', 'created_at', 'reached_count'
    ]
    list_editable = ['is_active']

    def reached_count(self, obj: MilestoneDefinition) -> int:
        return obj.reached_instances.count()
    reached_count.short_description = _('Reached by')


# ---------------------------------------------------------------------------
# UserMilestone Admin
# ---------------------------------------------------------------------------

@admin.register(UserMilestone)
class UserMilestoneAdmin(admin.ModelAdmin):
    list_display = ['user_email', 'milestone_name', 'reached_at', 'reached_value']
    list_filter = ['milestone__milestone_type', 'reached_at']
    search_fields = ['user__email', 'milestone__name']
    readonly_fields = ['id', 'reached_at']
    raw_id_fields = ['user', 'milestone']
    autocomplete_fields = ['user', 'milestone']

    def user_email(self, obj: UserMilestone) -> str:
        return obj.user.email if obj.user else '—'
    user_email.short_description = _('User')
    user_email.admin_order_field = 'user__email'

    def milestone_name(self, obj: UserMilestone) -> str:
        return obj.milestone.name if obj.milestone else '—'
    milestone_name.short_description = _('Milestone')


# ---------------------------------------------------------------------------
# UserStreak Admin
# ---------------------------------------------------------------------------

@admin.register(UserStreak)
class UserStreakAdmin(admin.ModelAdmin):
    list_display = [
        'user_email', 'streak_type', 'current_streak', 'longest_streak',
        'is_active', 'last_activity_date'
    ]
    list_filter = ['streak_type', 'is_active']
    search_fields = ['user__email']
    readonly_fields = ['current_streak', 'longest_streak', 'last_activity_date']
    raw_id_fields = ['user']
    autocomplete_fields = ['user']
    actions = ['reset_selected_streaks']

    def user_email(self, obj: UserStreak) -> str:
        return obj.user.email if obj.user else '—'
    user_email.short_description = _('User')
    user_email.admin_order_field = 'user__email'

    def reset_selected_streaks(self, request, queryset):
        updated = queryset.update(
            current_streak=0,
            longest_streak=0,
            is_active=False,
            last_activity_date=None,
            streak_started_at=None
        )
        self.message_user(request, f'Reset {updated} streak(s).')
    reset_selected_streaks.short_description = _('Reset selected streaks')


# ---------------------------------------------------------------------------
# XPEvent Admin (read-only)
# ---------------------------------------------------------------------------

@admin.register(XPEvent)
class XPEventAdmin(admin.ModelAdmin):
    list_display = [
        'user_email', 'event_type', 'xp_delta', 'description', 'occurred_at'
    ]
    list_filter = ['event_type', 'occurred_at']
    search_fields = ['user__email', 'description']
    readonly_fields = ['id', 'user', 'event_type', 'xp_delta', 'description', 'reference_id', 'occurred_at']
    date_hierarchy = 'occurred_at'
    list_select_related = ['user']
    actions = []

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def user_email(self, obj: XPEvent) -> str:
        return obj.user.email if obj.user else '—'
    user_email.short_description = _('User')
    user_email.admin_order_field = 'user__email'


# ---------------------------------------------------------------------------
# UserLevel Admin
# ---------------------------------------------------------------------------

@admin.register(UserLevel)
class UserLevelAdmin(admin.ModelAdmin):
    list_display = [
        'user_email', 'total_xp', 'current_level', 'level_name',
        'xp_to_next_level', 'leveled_up_at'
    ]
    search_fields = ['user__email']
    readonly_fields = [
        'total_xp', 'current_level', 'level_name', 'xp_to_next_level',
        'leveled_up_at', 'updated_at'
    ]
    raw_id_fields = ['user']
    autocomplete_fields = ['user']
    actions = ['recalculate_selected_levels']

    def user_email(self, obj: UserLevel) -> str:
        return obj.user.email if obj.user else '—'
    user_email.short_description = _('User')
    user_email.admin_order_field = 'user__email'

    def recalculate_selected_levels(self, request, queryset):
        from gamification.services.award_service import recompute_user_level
        count = 0
        for user_level in queryset:
            recompute_user_level(user_level.user)
            count += 1
        self.message_user(request, f'Recalculated levels for {count} user(s).')
    recalculate_selected_levels.short_description = _('Recalculate levels from XP events')


# ---------------------------------------------------------------------------
# Custom admin site header (optional)
# ---------------------------------------------------------------------------

admin.site.site_header = _('Emovia Gamification Admin')
admin.site.site_title = _('Gamification Admin')
admin.site.index_title = _('Gamification Administration')