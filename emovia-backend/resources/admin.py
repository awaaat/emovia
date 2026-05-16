"""
resources/admin.py

Django admin configuration for the resources app.
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.db.models import Count

from resources.models import (
    ResourceCategory,
    Resource,
    UserResourceProgress,
    ResourceFeedback,
    ResourceView,
    ResourceCollection,
    CollectionResource,
    CrisisHotline,
)


# ---------------------------------------------------------------------------
# Inline admins
# ---------------------------------------------------------------------------

class CollectionResourceInline(admin.TabularInline):
    model = CollectionResource
    fields = ['resource_link', 'sort_order']
    readonly_fields = ['resource_link']
    extra = 0
    can_delete = True
    ordering = ['sort_order']

    def resource_link(self, obj):
        url = reverse('admin:resources_resource_change', args=[obj.resource.pk])
        return format_html('<a href="{}">{}</a>', url, obj.resource.title)
    resource_link.short_description = _('Resource')


# ---------------------------------------------------------------------------
# ResourceCategory Admin
# ---------------------------------------------------------------------------

@admin.register(ResourceCategory)
class ResourceCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'parent', 'sort_order', 'is_active', 'resource_count']
    list_filter = ['is_active', 'parent']
    search_fields = ['name', 'slug', 'description']
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ['sort_order', 'is_active']
    actions = ['activate_categories', 'deactivate_categories']

    def resource_count(self, obj):
        return obj.resources.count()
    resource_count.short_description = _('Resources')

    def activate_categories(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} category(s) activated.')
    activate_categories.short_description = _('Activate selected categories')

    def deactivate_categories(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} category(s) deactivated.')
    deactivate_categories.short_description = _('Deactivate selected categories')


# ---------------------------------------------------------------------------
# Resource Admin
# ---------------------------------------------------------------------------

@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = [
        'title', 'resource_type', 'is_published', 'featured', 'is_crisis_resource',
        'view_count', 'helpful_percentage_badge', 'published_at'
    ]
    list_filter = ['resource_type', 'is_published', 'featured', 'is_crisis_resource', 'audience', 'created_at']
    search_fields = ['title', 'slug', 'summary', 'content']
    prepopulated_fields = {'slug': ('title',)}
    readonly_fields = [
        'view_count', 'helpful_count', 'not_helpful_count', 'completion_count',
        'created_at', 'updated_at', 'helpful_percentage_badge'
    ]
    list_editable = ['is_published', 'featured']
    date_hierarchy = 'published_at'
    actions = ['publish_selected', 'unpublish_selected', 'feature_selected', 'unfeature_selected']

    fieldsets = (
        ('Basic', {
            'fields': ('title', 'slug', 'summary', 'content', 'resource_type', 'categories', 'topics')
        }),
        ('Audience & Difficulty', {
            'fields': ('audience', 'difficulty', 'estimated_minutes')
        }),
        ('Media', {
            'fields': ('cover_image_url', 'video_url', 'audio_url', 'external_url', 'pdf_file')
        }),
        ('Crisis Resource', {
            'fields': ('is_crisis_resource', 'emergency_phone', 'emergency_instructions'),
            'classes': ('collapse',)
        }),
        ('Publishing', {
            'fields': ('is_published', 'featured', 'sort_order', 'published_at', 'unpublished_at')
        }),
        ('SEO', {
            'fields': ('meta_title', 'meta_description'),
            'classes': ('collapse',)
        }),
        ('Stats', {
            'fields': ('view_count', 'helpful_count', 'not_helpful_count', 'completion_count', 'helpful_percentage_badge'),
            'classes': ('collapse',)
        }),
        ('Audit', {
            'fields': ('created_by', 'updated_by', 'created_at', 'updated_at', 'deleted_at'),
            'classes': ('collapse',)
        }),
    )
    autocomplete_fields = ['categories', 'created_by', 'updated_by']

    def helpful_percentage_badge(self, obj):
        percentage = obj.helpful_percentage
        if percentage >= 80:
            color = 'green'
        elif percentage >= 50:
            color = 'orange'
        else:
            color = 'red'
        return format_html('<span style="color: {};">{}%</span>', color, percentage)
    helpful_percentage_badge.short_description = _('Helpful %')

    def publish_selected(self, request, queryset):
        from django.utils import timezone
        updated = queryset.update(is_published=True, published_at=timezone.now())
        self.message_user(request, f'{updated} resource(s) published.')
    publish_selected.short_description = _('Publish selected resources')

    def unpublish_selected(self, request, queryset):
        from django.utils import timezone
        updated = queryset.update(is_published=False, unpublished_at=timezone.now())
        self.message_user(request, f'{updated} resource(s) unpublished.')
    unpublish_selected.short_description = _('Unpublish selected resources')

    def feature_selected(self, request, queryset):
        updated = queryset.update(featured=True)
        self.message_user(request, f'{updated} resource(s) featured.')
    feature_selected.short_description = _('Feature selected resources')

    def unfeature_selected(self, request, queryset):
        updated = queryset.update(featured=False)
        self.message_user(request, f'{updated} resource(s) unfeatured.')
    unfeature_selected.short_description = _('Unfeature selected resources')


# ---------------------------------------------------------------------------
# UserResourceProgress Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(UserResourceProgress)
class UserResourceProgressAdmin(admin.ModelAdmin):
    list_display = ['user_link', 'resource_link', 'status', 'progress_percent', 'completed_at', 'updated_at']
    list_filter = ['status', 'completed_at']
    search_fields = ['user__email', 'resource__title']
    readonly_fields = [f.name for f in UserResourceProgress._meta.fields]
    list_select_related = ['user', 'resource']

    def user_link(self, obj):
        url = reverse('admin:users_user_change', args=[obj.user.pk])
        return format_html('<a href="{}">{}</a>', url, obj.user.email)
    user_link.short_description = _('User')
    user_link.admin_order_field = 'user__email'

    def resource_link(self, obj):
        url = reverse('admin:resources_resource_change', args=[obj.resource.pk])
        return format_html('<a href="{}">{}</a>', url, obj.resource.title)
    resource_link.short_description = _('Resource')
    resource_link.admin_order_field = 'resource__title'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# ResourceFeedback Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(ResourceFeedback)
class ResourceFeedbackAdmin(admin.ModelAdmin):
    list_display = ['user_link', 'resource_link', 'helpful', 'comment_short', 'created_at']
    list_filter = ['helpful', 'created_at']
    search_fields = ['user__email', 'resource__title', 'comment']
    readonly_fields = [f.name for f in ResourceFeedback._meta.fields]
    list_select_related = ['user', 'resource']

    def user_link(self, obj):
        url = reverse('admin:users_user_change', args=[obj.user.pk])
        return format_html('<a href="{}">{}</a>', url, obj.user.email)
    user_link.short_description = _('User')

    def resource_link(self, obj):
        url = reverse('admin:resources_resource_change', args=[obj.resource.pk])
        return format_html('<a href="{}">{}</a>', url, obj.resource.title)
    resource_link.short_description = _('Resource')

    def comment_short(self, obj):
        return obj.comment[:50] + '…' if len(obj.comment) > 50 else obj.comment
    comment_short.short_description = _('Comment')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# ResourceView Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(ResourceView)
class ResourceViewAdmin(admin.ModelAdmin):
    list_display = ['resource_link', 'user_link', 'viewed_at', 'ip_address']
    list_filter = ['viewed_at']
    search_fields = ['resource__title', 'user__email', 'ip_address']
    readonly_fields = [f.name for f in ResourceView._meta.fields]
    date_hierarchy = 'viewed_at'

    def resource_link(self, obj):
        url = reverse('admin:resources_resource_change', args=[obj.resource.pk])
        return format_html('<a href="{}">{}</a>', url, obj.resource.title)
    resource_link.short_description = _('Resource')

    def user_link(self, obj):
        if obj.user:
            url = reverse('admin:users_user_change', args=[obj.user.pk])
            return format_html('<a href="{}">{}</a>', url, obj.user.email)
        return 'Anonymous'
    user_link.short_description = _('User')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# ResourceCollection Admin
# ---------------------------------------------------------------------------

@admin.register(ResourceCollection)
class ResourceCollectionAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'audience', 'is_published', 'resource_count', 'sort_order']
    list_filter = ['audience', 'is_published']
    search_fields = ['name', 'slug', 'description']
    prepopulated_fields = {'slug': ('name',)}
    list_editable = ['is_published', 'sort_order']
    inlines = [CollectionResourceInline]
    actions = ['publish_selected', 'unpublish_selected']

    def resource_count(self, obj):
        return obj.resources.count()
    resource_count.short_description = _('Resources')

    def publish_selected(self, request, queryset):
        updated = queryset.update(is_published=True)
        self.message_user(request, f'{updated} collection(s) published.')
    publish_selected.short_description = _('Publish selected collections')

    def unpublish_selected(self, request, queryset):
        updated = queryset.update(is_published=False)
        self.message_user(request, f'{updated} collection(s) unpublished.')
    unpublish_selected.short_description = _('Unpublish selected collections')


# ---------------------------------------------------------------------------
# CrisisHotline Admin
# ---------------------------------------------------------------------------

@admin.register(CrisisHotline)
class CrisisHotlineAdmin(admin.ModelAdmin):
    list_display = ['name', 'country_code', 'region', 'phone_number', 'is_24h', 'is_active']
    list_filter = ['country_code', 'is_24h', 'is_active']
    search_fields = ['name', 'country_code', 'region', 'phone_number']
    list_editable = ['is_active']
    actions = ['activate_hotlines', 'deactivate_hotlines']

    def activate_hotlines(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} hotline(s) activated.')
    activate_hotlines.short_description = _('Activate selected hotlines')

    def deactivate_hotlines(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} hotline(s) deactivated.')
    deactivate_hotlines.short_description = _('Deactivate selected hotlines')


# ---------------------------------------------------------------------------
# Custom admin site header
# ---------------------------------------------------------------------------

admin.site.site_header = _('Emovia Resources Admin')
admin.site.site_title = _('Resources Admin')
admin.site.index_title = _('Resource Management')