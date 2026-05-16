"""
licensing/models/models.py

License management for on‑premise and enterprise deployments.

Design principles:
    - Support perpetual and time‑limited licenses.
    - Feature flags per license (enable/disable modules).
    - Seat limits (users, peers, clients, storage).
    - Activation tracking (how many instances running).
    - Offline activation support (signed license files).
    - Audit log for compliance.
"""

from __future__ import annotations

import uuid
import hashlib
import secrets
from decimal import Decimal
from typing import Optional, Dict, List, Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class LicenseStatus(models.TextChoices):
    ACTIVE = "active", _("Active")
    EXPIRED = "expired", _("Expired")
    SUSPENDED = "suspended", _("Suspended – temporarily disabled")
    REVOKED = "revoked", _("Revoked – permanently invalid")


class LicenseType(models.TextChoices):
    PERPETUAL = "perpetual", _("Perpetual – never expires")
    SUBSCRIPTION = "subscription", _("Subscription – expires after term")
    TRIAL = "trial", _("Trial – limited time and features")


class ActivationStatus(models.TextChoices):
    ACTIVE = "active", _("Active")
    DEACTIVATED = "deactivated", _("Deactivated")
    EXPIRED = "expired", _("Expired – license no longer valid")


class FeatureKey(models.TextChoices):
    """Standard feature keys used across products."""
    AI_ANALYSIS = "ai_analysis", _("AI text analysis")
    JOURNAL = "journal", _("Journal module")
    GAMIFICATION = "gamification", _("Gamification")
    MATCHING = "matching", _("Peer matching")
    MODERATION = "moderation", _("Content moderation")
    ANALYTICS = "analytics", _("Analytics dashboard")
    API_ACCESS = "api_access", _("REST API access")
    SSO = "sso", _("Single Sign‑On")
    AUDIT_LOGS = "audit_logs", _("Compliance audit logs")
    CUSTOM_BRANDING = "custom_branding", _("Custom branding/white‑label")
    EXPORT_DATA = "export_data", _("Data export (GDPR)")
    WEBHOOKS = "webhooks", _("Webhook integrations")


# ---------------------------------------------------------------------------
# 1. Product (what is being licensed)
# ---------------------------------------------------------------------------

class Product(models.Model):
    """
    Software product that can be licensed (e.g., "Emovia Enterprise", "Emovia Clinic").
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, db_index=True)
    description = models.TextField(blank=True)
    version = models.CharField(max_length=20, default="1.0")
    
    # Default limits (can be overridden per license)
    default_max_users = models.PositiveIntegerField(default=10)
    default_max_peers = models.PositiveIntegerField(default=5)
    default_max_clients = models.PositiveIntegerField(default=100)
    default_max_storage_gb = models.PositiveIntegerField(default=100)
    default_max_activations = models.PositiveIntegerField(default=1)
    
    # Available features for this product (list of FeatureKey values)
    available_features = models.JSONField(default=list, help_text=_("List of feature keys available in this product."))
    
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = _("product")
        verbose_name_plural = _("products")
        ordering = ["name"]
    
    def __str__(self):
        return f"{self.name} v{self.version}"


# ---------------------------------------------------------------------------
# 2. License (customer entitlement)
# ---------------------------------------------------------------------------

class License(models.Model):
    """
    License issued to a customer. Contains all entitlements.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    # License identification
    license_key = models.CharField(
        max_length=36, unique=True, db_index=True,
        help_text=_("Public license key (UUID format)"),
    )
    license_secret = models.CharField(
        max_length=64, blank=True,
        help_text=_("Secret for signed license files (optional)"),
    )
    
    # Customer
    customer_name = models.CharField(max_length=255)
    customer_email = models.EmailField()
    customer_company = models.CharField(max_length=255, blank=True)
    
    # Product association
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="licenses")
    
    # License type and dates
    license_type = models.CharField(max_length=15, choices=LicenseType.choices, default=LicenseType.SUBSCRIPTION)
    issued_at = models.DateTimeField(default=timezone.now)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField(null=True, blank=True)  # null for perpetual
    status = models.CharField(max_length=10, choices=LicenseStatus.choices, default=LicenseStatus.ACTIVE)
    
    # Seat limits (override product defaults)
    max_users = models.PositiveIntegerField(default=10)
    max_peers = models.PositiveIntegerField(default=5)
    max_clients = models.PositiveIntegerField(default=100)
    max_storage_gb = models.PositiveIntegerField(default=100)
    max_activations = models.PositiveIntegerField(default=1)
    
    # Feature flags enabled for this license (JSON array of feature keys)
    enabled_features = models.JSONField(default=list, help_text=_("List of feature keys enabled."))
    
    # Additional metadata
    metadata = models.JSONField(default=dict, blank=True, help_text=_("Custom fields (e.g., PO number, sales rep)"))
    
    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)
    
    class Meta:
        verbose_name = _("license")
        verbose_name_plural = _("licenses")
        ordering = ["-issued_at"]
        indexes = [
            models.Index(fields=["license_key", "status"]),
            models.Index(fields=["customer_email", "status"]),
            models.Index(fields=["valid_until"]),
        ]
    
    def __str__(self):
        return f"License {self.license_key[:8]}... for {self.customer_name}"
    
    @property
    def is_valid(self) -> bool:
        """Check if license is currently valid (active and not expired)."""
        if self.status != LicenseStatus.ACTIVE:
            return False
        if self.license_type == LicenseType.PERPETUAL:
            return True
        if self.valid_until and self.valid_until > timezone.now():
            return True
        return False
    
    @property
    def days_remaining(self) -> Optional[int]:
        """Days until expiration, or None for perpetual."""
        if self.license_type == LicenseType.PERPETUAL or not self.valid_until:
            return None
        remaining = (self.valid_until - timezone.now()).days
        return max(0, remaining)
    
    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.status = LicenseStatus.REVOKED
        self.save(update_fields=["deleted_at", "status"])


# ---------------------------------------------------------------------------
# 3. License Activation (server/instance registration)
# ---------------------------------------------------------------------------

class LicenseActivation(models.Model):
    """
    Activation record – each instance of the software running under a license.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name="activations")
    
    # Activation identification
    activation_code = models.CharField(max_length=64, unique=True, db_index=True)
    instance_id = models.CharField(max_length=255, db_index=True, help_text=_("Unique identifier of the server/instance."))
    
    # Server metadata
    hostname = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    software_version = models.CharField(max_length=20, blank=True)
    
    # Status
    status = models.CharField(max_length=15, choices=ActivationStatus.choices, default=ActivationStatus.ACTIVE)
    activated_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    deactivated_at = models.DateTimeField(null=True, blank=True)
    
    # Offline activation signed payload (optional)
    offline_signed_payload = models.TextField(blank=True, help_text=_("Signed license file for air‑gapped environments."))
    
    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = _("license activation")
        verbose_name_plural = _("license activations")
        ordering = ["-activated_at"]
        unique_together = [("license", "instance_id")]
        indexes = [
            models.Index(fields=["license", "status"]),
            models.Index(fields=["instance_id", "status"]),
            models.Index(fields=["last_seen_at"]),
        ]
    
    def __str__(self):
        return f"Activation {self.instance_id[:12]}... for license {self.license.license_key[:8]}..."
    
    def deactivate(self):
        self.status = ActivationStatus.DEACTIVATED
        self.deactivated_at = timezone.now()
        self.save(update_fields=["status", "deactivated_at"])


# ---------------------------------------------------------------------------
# 4. License Usage (telemetry, optional)
# ---------------------------------------------------------------------------

class LicenseUsage(models.Model):
    """
    Usage telemetry reported by licensed instances (optional, for enforcement).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    activation = models.ForeignKey(LicenseActivation, on_delete=models.CASCADE, related_name="usage_reports")
    
    # Counts at time of report
    current_users = models.PositiveIntegerField(default=0)
    current_peers = models.PositiveIntegerField(default=0)
    current_clients = models.PositiveIntegerField(default=0)
    storage_used_gb = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    
    # Timestamp of the reported data
    reported_at = models.DateTimeField()
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = _("license usage")
        verbose_name_plural = _("license usage")
        ordering = ["-reported_at"]
        indexes = [
            models.Index(fields=["activation", "reported_at"]),
        ]
    
    def __str__(self):
        return f"Usage for {self.activation.instance_id} at {self.reported_at}"


# ---------------------------------------------------------------------------
# 5. License Audit Log (immutable trail)
# ---------------------------------------------------------------------------

class LicenseAuditLog(models.Model):
    """
    Immutable log of all license-related events.
    """
    class ActionType(models.TextChoices):
        CREATED = "created", _("License created")
        UPDATED = "updated", _("License updated")
        ACTIVATED = "activated", _("Instance activated")
        DEACTIVATED = "deactivated", _("Instance deactivated")
        SUSPENDED = "suspended", _("License suspended")
        REVOKED = "revoked", _("License revoked")
        RENEWED = "renewed", _("License renewed")
        FEATURE_CHANGE = "feature_change", _("Feature flags changed")
        LIMIT_CHANGE = "limit_change", _("Seat limits changed")
        USAGE_OVERAGE = "usage_overage", _("Usage exceeded license limits")
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name="audit_logs")
    activation = models.ForeignKey(LicenseActivation, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs")
    
    action = models.CharField(max_length=20, choices=ActionType.choices, db_index=True)
    message = models.TextField()
    old_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    
    # Who performed the action (admin user or system)
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="license_audits")
    actor_type = models.CharField(max_length=20, default="admin", choices=[("admin", "Admin"), ("system", "System"), ("api", "API")])
    
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    
    class Meta:
        verbose_name = _("license audit log")
        verbose_name_plural = _("license audit logs")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["license", "created_at"]),
            models.Index(fields=["action", "created_at"]),
        ]
    
    def __str__(self):
        return f"{self.action} on license {self.license.license_key[:8]} at {self.created_at}"


# ---------------------------------------------------------------------------
# 6. License Key Generation Utility (optional)
# ---------------------------------------------------------------------------

def generate_license_key() -> str:
    """Generate a new license key (UUID4 hex)."""
    return str(uuid.uuid4()).upper()


def generate_license_secret() -> str:
    """Generate a secret for signed license files (32 bytes hex)."""
    return secrets.token_hex(32)


# ---------------------------------------------------------------------------
# 7. Helper: Create trial license
# ---------------------------------------------------------------------------

def create_trial_license(
    customer_email: str,
    customer_name: str,
    product: Product,
    days_valid: int = 30,
) -> License:
    """Create a trial license with standard trial features."""
    valid_from = timezone.now()
    valid_until = valid_from + timezone.timedelta(days=days_valid)
    
    # Default trial features (subset)
    trial_features = [
        FeatureKey.AI_ANALYSIS,
        FeatureKey.JOURNAL,
        FeatureKey.MATCHING,
        FeatureKey.MODERATION,
    ]
    
    license = License.objects.create(
        license_key=generate_license_key(),
        license_secret=generate_license_secret(),
        customer_name=customer_name,
        customer_email=customer_email,
        product=product,
        license_type=LicenseType.TRIAL,
        valid_from=valid_from,
        valid_until=valid_until,
        max_users=10,
        max_peers=3,
        max_clients=50,
        max_storage_gb=5,
        max_activations=1,
        enabled_features=trial_features,
    )
    return license
