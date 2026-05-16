"""
licensing/admin.py

Django admin configuration for the licensing app.

Design principles:
    - Read‑only for sensitive data (license_secret, activation logs)
    - Custom actions for renew, suspend, revoke
    - Inline display of activations and audit logs
    - Search by license key, customer name, email
    - Filters by status, license type, product
"""

from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from django.db.models import Count

from licensing.models import (
    Product,
    License,
    LicenseActivation,
    LicenseUsage,
    LicenseAuditLog,
    LicenseStatus,
    LicenseType,
    ActivationStatus,
)


# ---------------------------------------------------------------------------
# Inline admins
# ---------------------------------------------------------------------------

class LicenseActivationInline(admin.TabularInline):
    """Inline activations within License admin."""
    model = LicenseActivation
    fields = ['instance_id', 'hostname', 'status', 'activated_at', 'last_seen_at']
    readonly_fields = ['instance_id', 'hostname', 'activated_at', 'last_seen_at']
    extra = 0
    can_delete = False
    show_change_link = True
    max_num = 10


class LicenseAuditLogInline(admin.TabularInline):
    """Inline audit logs within License admin."""
    model = LicenseAuditLog
    fields = ['action', 'message', 'created_at']
    readonly_fields = ['action', 'message', 'created_at']
    extra = 0
    can_delete = False
    max_num = 20


# ---------------------------------------------------------------------------
# Product Admin
# ---------------------------------------------------------------------------

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ['name', 'slug', 'version', 'default_max_users', 'is_active', 'created_at']
    list_filter = ['is_active', 'created_at']
    search_fields = ['name', 'slug', 'description']
    prepopulated_fields = {'slug': ('name',)}
    fieldsets = (
        ('Identity', {'fields': ('name', 'slug', 'description', 'version')}),
        ('Default Limits', {'fields': ('default_max_users', 'default_max_peers', 'default_max_clients', 'default_max_storage_gb', 'default_max_activations')}),
        ('Features', {'fields': ('available_features',)}),
        ('Status', {'fields': ('is_active',)}),
        ('Audit', {'fields': ('created_at', 'updated_at'), 'classes': ('collapse',)}),
    )
    readonly_fields = ['created_at', 'updated_at']
    list_editable = ['is_active']
    actions = ['activate_products', 'deactivate_products']

    def activate_products(self, request, queryset):
        updated = queryset.update(is_active=True)
        self.message_user(request, f'{updated} product(s) activated.')
    activate_products.short_description = _('Activate selected products')

    def deactivate_products(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} product(s) deactivated.')
    deactivate_products.short_description = _('Deactivate selected products')


# ---------------------------------------------------------------------------
# License Admin
# ---------------------------------------------------------------------------

@admin.register(License)
class LicenseAdmin(admin.ModelAdmin):
    list_display = [
        'license_key_short', 'customer_name', 'customer_email', 'product_name',
        'license_type', 'status', 'is_valid_badge', 'activation_count', 'created_at'
    ]
    list_filter = ['status', 'license_type', 'product', 'created_at']
    search_fields = ['license_key', 'customer_name', 'customer_email', 'customer_company']
    readonly_fields = [
        'license_key', 'license_secret', 'issued_at', 'created_at', 'updated_at'
    ]
    inlines = [LicenseActivationInline, LicenseAuditLogInline]
    fieldsets = (
        ('License Identification', {
            'fields': ('license_key', 'license_secret', 'product', 'license_type')
        }),
        ('Customer', {
            'fields': ('customer_name', 'customer_email', 'customer_company')
        }),
        ('Validity', {
            'fields': ('valid_from', 'valid_until', 'status')
        }),
        ('Limits', {
            'fields': ('max_users', 'max_peers', 'max_clients', 'max_storage_gb', 'max_activations')
        }),
        ('Features', {
            'fields': ('enabled_features',)
        }),
        ('Metadata', {
            'fields': ('metadata',),
            'classes': ('collapse',)
        }),
        ('Audit', {
            'fields': ('issued_at', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    list_select_related = ['product']
    actions = ['activate_licenses', 'suspend_licenses', 'revoke_licenses', 'renew_selected']

    def license_key_short(self, obj):
        return obj.license_key[:8] + '…'
    license_key_short.short_description = _('License Key')
    license_key_short.admin_order_field = 'license_key'

    def product_name(self, obj):
        return obj.product.name
    product_name.short_description = _('Product')
    product_name.admin_order_field = 'product__name'

    def activation_count(self, obj):
        count = obj.activations.filter(status=ActivationStatus.ACTIVE).count()
        return format_html('<span style="font-weight: bold;">{}</span> / {}', count, obj.max_activations)
    activation_count.short_description = _('Activations')

    def is_valid_badge(self, obj):
        if obj.is_valid:
            return format_html('<span style="color: green;">✓ Valid</span>')
        return format_html('<span style="color: red;">✗ Invalid</span>')
    is_valid_badge.short_description = _('Status')

    def activate_licenses(self, request, queryset):
        updated = queryset.update(status=LicenseStatus.ACTIVE)
        self.message_user(request, f'{updated} license(s) activated.')
    activate_licenses.short_description = _('Activate selected licenses')

    def suspend_licenses(self, request, queryset):
        updated = queryset.update(status=LicenseStatus.SUSPENDED)
        self.message_user(request, f'{updated} license(s) suspended.')
    suspend_licenses.short_description = _('Suspend selected licenses')

    def revoke_licenses(self, request, queryset):
        updated = queryset.update(status=LicenseStatus.REVOKED)
        # Deactivate all activations
        for license in queryset:
            license.activations.filter(status=ActivationStatus.ACTIVE).update(
                status=ActivationStatus.DEACTIVATED,
                deactivated_at=timezone.now()
            )
        self.message_user(request, f'{updated} license(s) revoked.')
    revoke_licenses.short_description = _('Revoke selected licenses')

    def renew_selected(self, request, queryset):
        from django.utils import timezone
        import datetime
        for license in queryset:
            if license.license_type != LicenseType.PERPETUAL and license.valid_until:
                license.valid_until = license.valid_until + datetime.timedelta(days=365)
                license.status = LicenseStatus.ACTIVE
                license.save()
        self.message_user(request, f'Renewed {queryset.count()} license(s) by 1 year.')
    renew_selected.short_description = _('Renew selected licenses (+1 year)')


# ---------------------------------------------------------------------------
# LicenseActivation Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(LicenseActivation)
class LicenseActivationAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'instance_id_short', 'license_link', 'hostname',
        'status', 'activated_at', 'last_seen_at', 'is_stale'
    ]
    list_filter = ['status', 'activated_at', 'license__product']
    search_fields = ['instance_id', 'hostname', 'license__license_key', 'license__customer_email']
    readonly_fields = [f.name for f in LicenseActivation._meta.fields]
    list_select_related = ['license']

    def instance_id_short(self, obj):
        return obj.instance_id[:12] + '…' if len(obj.instance_id) > 12 else obj.instance_id
    instance_id_short.short_description = _('Instance ID')

    def license_link(self, obj):
        url = reverse('admin:licensing_license_change', args=[obj.license.pk])
        return format_html('<a href="{}">{}</a>', url, obj.license.license_key[:8] + '…')
    license_link.short_description = _('License')
    license_link.admin_order_field = 'license__license_key'

    def is_stale(self, obj):
        from django.utils import timezone
        from django.conf import settings
        timeout_hours = getattr(settings, 'LICENSE_HEARTBEAT_TIMEOUT_HOURS', 24)
        if obj.status == ActivationStatus.ACTIVE and obj.last_seen_at:
            if (timezone.now() - obj.last_seen_at).total_seconds() > timeout_hours * 3600:
                return format_html('<span style="color: orange;">⚠️ Stale</span>')
        return '—'
    is_stale.short_description = _('Stale')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# LicenseUsage Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(LicenseUsage)
class LicenseUsageAdmin(admin.ModelAdmin):
    list_display = ['id', 'activation_link', 'current_users', 'current_peers', 'current_clients', 'reported_at']
    list_filter = ['reported_at']
    search_fields = ['activation__instance_id', 'activation__license__license_key']
    readonly_fields = [f.name for f in LicenseUsage._meta.fields]
    date_hierarchy = 'reported_at'

    def activation_link(self, obj):
        url = reverse('admin:licensing_licenseactivation_change', args=[obj.activation.pk])
        return format_html('<a href="{}">{}</a>', url, obj.activation.instance_id[:12] + '…')
    activation_link.short_description = _('Activation')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# LicenseAuditLog Admin (read‑only)
# ---------------------------------------------------------------------------

@admin.register(LicenseAuditLog)
class LicenseAuditLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'license_link', 'action', 'message_short', 'actor_info', 'created_at']
    list_filter = ['action', 'actor_type', 'created_at']
    search_fields = ['license__license_key', 'license__customer_email', 'message']
    readonly_fields = [f.name for f in LicenseAuditLog._meta.fields]
    date_hierarchy = 'created_at'

    def license_link(self, obj):
        url = reverse('admin:licensing_license_change', args=[obj.license.pk])
        return format_html('<a href="{}">{}</a>', url, obj.license.license_key[:8] + '…')
    license_link.short_description = _('License')

    def message_short(self, obj):
        return obj.message[:50] + '…' if len(obj.message) > 50 else obj.message
    message_short.short_description = _('Message')

    def actor_info(self, obj):
        if obj.actor:
            return format_html('{} (admin)', obj.actor.email)
        return obj.actor_type
    actor_info.short_description = _('Actor')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Custom admin site header
# ---------------------------------------------------------------------------

admin.site.site_header = _('Emovia Licensing Admin')
admin.site.site_title = _('Licensing Admin')
admin.site.index_title = _('License Management')