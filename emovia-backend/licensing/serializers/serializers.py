"""
licensing/serializers/serializers.py

REST serializers for license management.

Design principles:
    - Separate serializers for list, detail, create, update where needed.
    - Read‑only fields for audit timestamps and derived properties.
    - Nested representations for related models (product, activations).
    - Validation for license dates, unique constraints, seat limits.
    - Admin serializers include secret fields; regular serializers exclude them.
"""

from rest_framework import serializers
from django.utils import timezone
from typing import Dict, Any, Optional

from licensing.models import (
    Product,
    License,
    LicenseActivation,
    LicenseUsage,
    LicenseAuditLog,
    LicenseStatus,
    LicenseType,
    ActivationStatus,
    FeatureKey,
    generate_license_key,
    generate_license_secret,
)


# ---------------------------------------------------------------------------
# Product serializers
# ---------------------------------------------------------------------------

class ProductSerializer(serializers.ModelSerializer):
    """Full product detail."""
    class Meta:
        model = Product
        fields = [
            "id", "name", "slug", "description", "version",
            "default_max_users", "default_max_peers", "default_max_clients",
            "default_max_storage_gb", "default_max_activations",
            "available_features", "is_active", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class ProductListSerializer(serializers.ModelSerializer):
    """Lightweight product list view."""
    class Meta:
        model = Product
        fields = ["id", "name", "slug", "version", "is_active"]


class ProductCreateSerializer(serializers.ModelSerializer):
    """Create a new product."""
    class Meta:
        model = Product
        fields = [
            "name", "slug", "description", "version",
            "default_max_users", "default_max_peers", "default_max_clients",
            "default_max_storage_gb", "default_max_activations",
            "available_features",
        ]

    def validate_slug(self, value):
        if Product.objects.filter(slug=value).exists():
            raise serializers.ValidationError("Product with this slug already exists.")
        return value


# ---------------------------------------------------------------------------
# License serializers
# ---------------------------------------------------------------------------

class LicenseSerializer(serializers.ModelSerializer):
    """Full license detail (excludes secret)."""
    product_name = serializers.CharField(source="product.name", read_only=True)
    is_valid = serializers.BooleanField(read_only=True)
    days_remaining = serializers.IntegerField(read_only=True)
    activation_count = serializers.SerializerMethodField()

    class Meta:
        model = License
        fields = [
            "id", "license_key", "customer_name", "customer_email", "customer_company",
            "product", "product_name", "license_type", "issued_at", "valid_from",
            "valid_until", "status", "max_users", "max_peers", "max_clients",
            "max_storage_gb", "max_activations", "enabled_features", "metadata",
            "is_valid", "days_remaining", "activation_count", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "license_key", "issued_at", "created_at", "updated_at",
                            "is_valid", "days_remaining", "activation_count"]

    def get_activation_count(self, obj: License) -> int:
        return obj.activations.filter(status=ActivationStatus.ACTIVE).count()


class LicenseListSerializer(serializers.ModelSerializer):
    """Lightweight license list view."""
    product_name = serializers.CharField(source="product.name", read_only=True)
    is_valid = serializers.BooleanField(read_only=True)

    class Meta:
        model = License
        fields = [
            "id", "license_key", "customer_name", "customer_email", "product_name",
            "license_type", "valid_until", "status", "is_valid", "created_at",
        ]
        read_only_fields = fields


class LicenseCreateSerializer(serializers.ModelSerializer):
    """Create a new license (admin only)."""
    class Meta:
        model = License
        fields = [
            "customer_name", "customer_email", "customer_company",
            "product", "license_type", "valid_from", "valid_until",
            "max_users", "max_peers", "max_clients", "max_storage_gb",
            "max_activations", "enabled_features", "metadata",
        ]

    def validate(self, attrs):
        license_type = attrs.get("license_type")
        valid_until = attrs.get("valid_until")
        if license_type != LicenseType.PERPETUAL and not valid_until:
            raise serializers.ValidationError(
                {"valid_until": "Valid until date is required for subscription or trial licenses."}
            )
        if valid_until and valid_until <= timezone.now():
            raise serializers.ValidationError(
                {"valid_until": "Valid until date must be in the future."}
            )
        return attrs

    def create(self, validated_data):
        # Generate license key and secret
        validated_data["license_key"] = generate_license_key()
        validated_data["license_secret"] = generate_license_secret()
        # Set issued_at to now
        validated_data["issued_at"] = timezone.now()
        # If no valid_from, use now
        if "valid_from" not in validated_data:
            validated_data["valid_from"] = timezone.now()
        return super().create(validated_data)


class LicenseUpdateSerializer(serializers.ModelSerializer):
    """Update an existing license (admin only)."""
    class Meta:
        model = License
        fields = [
            "customer_name", "customer_email", "customer_company",
            "license_type", "valid_from", "valid_until", "status",
            "max_users", "max_peers", "max_clients", "max_storage_gb",
            "max_activations", "enabled_features", "metadata",
        ]

    def validate(self, attrs):
        if "valid_until" in attrs and attrs["valid_until"]:
            if attrs["valid_until"] <= timezone.now():
                raise serializers.ValidationError(
                    {"valid_until": "Valid until date must be in the future."}
                )
        return attrs


class LicenseRenewSerializer(serializers.Serializer):
    """Renew a license (extend valid_until)."""
    valid_until = serializers.DateTimeField()
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True)

    def validate_valid_until(self, value):
        if value <= timezone.now():
            raise serializers.ValidationError("Valid until date must be in the future.")
        return value


# ---------------------------------------------------------------------------
# License Activation serializers
# ---------------------------------------------------------------------------

class LicenseActivationSerializer(serializers.ModelSerializer):
    """Activation detail (excludes offline_signed_payload for security)."""
    license_key = serializers.CharField(source="license.license_key", read_only=True)
    customer_name = serializers.CharField(source="license.customer_name", read_only=True)
    is_active = serializers.SerializerMethodField()

    class Meta:
        model = LicenseActivation
        fields = [
            "id", "license_key", "customer_name", "activation_code", "instance_id",
            "hostname", "ip_address", "software_version", "status",
            "activated_at", "last_seen_at", "deactivated_at", "is_active",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "activation_code", "activated_at", "created_at", "updated_at", "is_active"]

    def get_is_active(self, obj: LicenseActivation) -> bool:
        return obj.status == ActivationStatus.ACTIVE


class LicenseActivationCreateSerializer(serializers.Serializer):
    """Create a new activation (called by client during installation)."""
    license_key = serializers.CharField(max_length=36, help_text="License key provided to customer.")
    instance_id = serializers.CharField(max_length=255, help_text="Unique server/instance identifier.")
    hostname = serializers.CharField(max_length=255, required=False, allow_blank=True)
    software_version = serializers.CharField(max_length=20, required=False, allow_blank=True)

    def validate_license_key(self, value):
        try:
            license = License.objects.get(license_key=value, deleted_at__isnull=True)
        except License.DoesNotExist:
            raise serializers.ValidationError("Invalid license key.")
        if not license.is_valid:
            raise serializers.ValidationError("License is not active or has expired.")
        return value

    def validate(self, attrs):
        license = License.objects.get(license_key=attrs["license_key"])
        active_count = license.activations.filter(status=ActivationStatus.ACTIVE).count()
        if active_count >= license.max_activations:
            raise serializers.ValidationError(
                f"Maximum activations reached ({license.max_activations}). Deactivate an existing activation first."
            )
        return attrs


class LicenseActivationDeactivateSerializer(serializers.Serializer):
    """Deactivate an activation (called by client)."""
    instance_id = serializers.CharField(max_length=255)


class LicenseActivationHeartbeatSerializer(serializers.Serializer):
    """Update last_seen_at for an activation."""
    instance_id = serializers.CharField(max_length=255)
    current_users = serializers.IntegerField(required=False, allow_null=True)
    current_peers = serializers.IntegerField(required=False, allow_null=True)
    current_clients = serializers.IntegerField(required=False, allow_null=True)
    storage_used_gb = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)


# ---------------------------------------------------------------------------
# License Usage serializers
# ---------------------------------------------------------------------------

class LicenseUsageSerializer(serializers.ModelSerializer):
    """Usage report serializer (read‑only)."""
    instance_id = serializers.CharField(source="activation.instance_id", read_only=True)

    class Meta:
        model = LicenseUsage
        fields = [
            "id", "instance_id", "current_users", "current_peers", "current_clients",
            "storage_used_gb", "reported_at", "created_at",
        ]
        read_only_fields = fields


class LicenseUsageCreateSerializer(serializers.Serializer):
    """Report usage from an activated instance."""
    instance_id = serializers.CharField(max_length=255)
    current_users = serializers.IntegerField(min_value=0, default=0)
    current_peers = serializers.IntegerField(min_value=0, default=0)
    current_clients = serializers.IntegerField(min_value=0, default=0)
    storage_used_gb = serializers.DecimalField(max_digits=10, decimal_places=2, default=0)


# ---------------------------------------------------------------------------
# License Audit Log serializers (read‑only)
# ---------------------------------------------------------------------------

class LicenseAuditLogSerializer(serializers.ModelSerializer):
    """Audit log entry (read‑only)."""
    license_key = serializers.CharField(source="license.license_key", read_only=True)
    actor_email = serializers.EmailField(source="actor.email", read_only=True, allow_null=True)

    class Meta:
        model = LicenseAuditLog
        fields = [
            "id", "license_key", "activation_id", "action", "message",
            "old_value", "new_value", "actor_email", "actor_type",
            "ip_address", "user_agent", "created_at",
        ]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# Dashboard summary serializer
# ---------------------------------------------------------------------------

class LicenseDashboardSummarySerializer(serializers.Serializer):
    """Aggregated stats for license management dashboard."""
    total_licenses = serializers.IntegerField()
    active_licenses = serializers.IntegerField()
    expired_licenses = serializers.IntegerField()
    expiring_soon = serializers.IntegerField()
    total_activations = serializers.IntegerField()
    total_usage_reports = serializers.IntegerField()
    recent_licenses = LicenseListSerializer(many=True)


# ---------------------------------------------------------------------------
# Offline activation serializers
# ---------------------------------------------------------------------------

class OfflineActivationRequestSerializer(serializers.Serializer):
    """Request payload for offline activation (client generates a machine fingerprint)."""
    license_key = serializers.CharField(max_length=36)
    machine_fingerprint = serializers.CharField(max_length=255, help_text="Unique hardware/software fingerprint.")
    hostname = serializers.CharField(max_length=255, required=False)


class OfflineActivationResponseSerializer(serializers.Serializer):
    """Response with signed license file (server returns)."""
    activation_code = serializers.UUIDField()
    signed_payload = serializers.CharField(help_text="Signed license file (base64) to be installed client-side.")
    expires_at = serializers.DateTimeField()