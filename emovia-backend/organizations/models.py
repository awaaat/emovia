"""
organization/models/models.py

Multi‑tenant organization management for the Emovia platform.

Design principles:
    - Strict data isolation: queries always filtered by organization.
    - Soft‑deletable organizations (preserve audit trail).
    - Role‑based access: owner, admin, member, peer, client per org.
    - Feature flags per organization (enable/disable modules).
    - Billing & subscriptions: tiered plans, seat counts, payment tracking.
    - Invitations with expiry and role assignment.
    - Audit log of all organization‑level changes.

Use cases:
    - Universities: each university has its own org, students/clients + peer supporters.
    - Employee wellness programs: each company is an org, employees as clients.
    - Franchise model: multiple clinics under one brand, each clinic an org.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Optional, List, Dict, Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from users.models import User  # assuming User model exists with role field

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class OrganizationTier(models.TextChoices):
    """Subscription tier for the organization."""
    FREE = "free", _("Free – limited features, up to 10 users")
    BASIC = "basic", _("Basic – core features, up to 100 users")
    PROFESSIONAL = "professional", _("Professional – full features, up to 500 users")
    ENTERPRISE = "enterprise", _("Enterprise – custom limits, SLA, dedicated support")


class OrganizationRole(models.TextChoices):
    """User role within an organization."""
    OWNER = "owner", _("Owner – full control, can delete org")
    ADMIN = "admin", _("Admin – manage users, settings, billing")
    MANAGER = "manager", _("Manager – view analytics, moderate content")
    PEER = "peer", _("Peer – provide support to clients")
    CLIENT = "client", _("Client – receive support")


class InvitationStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    ACCEPTED = "accepted", _("Accepted")
    EXPIRED = "expired", _("Expired")
    CANCELLED = "cancelled", _("Cancelled")


class BillingPeriod(models.TextChoices):
    MONTHLY = "monthly", _("Monthly")
    YEARLY = "yearly", _("Yearly")


class PaymentStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    PAID = "paid", _("Paid")
    FAILED = "failed", _("Failed")
    REFUNDED = "refunded", _("Refunded")
    OVERDUE = "overdue", _("Overdue")


class AuditAction(models.TextChoices):
    CREATE = "create", _("Create")
    UPDATE = "update", _("Update")
    DELETE = "delete", _("Delete")
    INVITE = "invite", _("Invite")
    JOIN = "join", _("Join")
    LEAVE = "leave", _("Leave")
    ROLE_CHANGE = "role_change", _("Role Change")
    SETTING_CHANGE = "setting_change", _("Setting Change")
    SUBSCRIPTION_CHANGE = "subscription_change", _("Subscription Change")


# ---------------------------------------------------------------------------
# 1. Organization (core tenant)
# ---------------------------------------------------------------------------

class Organization(models.Model):
    """
    Root tenant model. All users, sessions, journal entries, etc., are scoped to an org.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(
        max_length=100, unique=True, db_index=True,
        validators=[RegexValidator(r'^[a-z0-9-]+$', 'Only lowercase letters, numbers, and hyphens.')],
        help_text=_("Unique URL identifier (e.g., 'acme-university')."),
    )
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255, blank=True, help_text=_("Legal entity name for invoicing."))

    # Contact
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    website = models.URLField(blank=True)

    # Address (for billing)
    address_line1 = models.CharField(max_length=255, blank=True)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=2, blank=True)

    # Branding (white‑label)
    logo_url = models.URLField(blank=True, help_text=_("Organization logo URL."))
    favicon_url = models.URLField(blank=True)
    primary_color = models.CharField(max_length=7, default="#6C63FF", help_text=_("Hex colour for branding."))
    secondary_color = models.CharField(max_length=7, default="#4CAF50")
    email_logo_url = models.URLField(blank=True, help_text=_("Logo for email footers."))

    # Subscription & tier
    tier = models.CharField(
        max_length=20, choices=OrganizationTier.choices,
        default=OrganizationTier.FREE, db_index=True,
    )
    subscription_start = models.DateTimeField(null=True, blank=True)
    subscription_end = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True, help_text=_("If false, org is suspended."))

    # Limits (denormalised from tier, but can be overridden for enterprise)
    max_users = models.PositiveIntegerField(default=10, help_text=_("Maximum number of users across all roles."))
    max_peers = models.PositiveIntegerField(default=5, help_text=_("Maximum peer supporters."))
    max_clients = models.PositiveIntegerField(default=50, help_text=_("Maximum clients."))
    storage_limit_mb = models.PositiveIntegerField(default=1000, help_text=_("Storage limit in MB."))
    features = models.JSONField(
        default=dict,
        help_text=_("Feature flags: {'journal': True, 'gamification': False, 'ai_reflection': True, ...}"),
    )

    # Compliance
    data_residency = models.CharField(max_length=10, default="US", help_text=_("AWS region: US, EU, APAC."))
    rrequires_consent = models.BooleanField(default=True, help_text=_("Require custom consent form on signup."))
    consent_version = models.CharField(max_length=20, blank=True)

    # Metadata
    settings = models.JSONField(default=dict, blank=True, help_text=_("Custom JSON settings."))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True, help_text=_("Soft delete."))

    class Meta:
        verbose_name = _("organization")
        verbose_name_plural = _("organizations")
        ordering = ["name"]
        indexes = [
            models.Index(fields=["slug"]),
            models.Index(fields=["tier", "is_active"]),
            models.Index(fields=["subscription_end"]),
        ]

    def __str__(self):
        return self.name

    @property
    def is_suspended(self) -> bool:
        return not self.is_active or (self.subscription_end and self.subscription_end < timezone.now())

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.is_active = False
        self.save(update_fields=["deleted_at", "is_active"])


# ---------------------------------------------------------------------------
# 2. Organization Membership (user ↔ org, with role)
# ---------------------------------------------------------------------------

class OrganizationMembership(models.Model):
    """
    User's affiliation with an organization, their role, and joined/left timestamps.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="memberships",
    )
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="organization_memberships",
    )
    role = models.CharField(max_length=10, choices=OrganizationRole.choices, default=OrganizationRole.CLIENT)
    is_active = models.BooleanField(default=True, db_index=True, help_text=_("False if user left or was removed."))

    # Invitation tracking
    invited_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="org_invitations_sent",
    )
    invited_at = models.DateTimeField(null=True, blank=True)
    joined_at = models.DateTimeField(null=True, blank=True)
    left_at = models.DateTimeField(null=True, blank=True)

    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("organization membership")
        verbose_name_plural = _("organization memberships")
        unique_together = [("organization", "user")]
        indexes = [
            models.Index(fields=["organization", "role"]),
            models.Index(fields=["user", "is_active"]),
        ]

    def __str__(self):
        return f"{self.user.email} → {self.organization.name} ({self.role})"

    def activate(self):
        """Called when user accepts invitation."""
        self.is_active = True
        self.joined_at = timezone.now()
        self.save(update_fields=["is_active", "joined_at"])

    def deactivate(self):
        """Called when user leaves or is removed."""
        self.is_active = False
        self.left_at = timezone.now()
        self.save(update_fields=["is_active", "left_at"])


# ---------------------------------------------------------------------------
# 3. Invitation (join an organization)
# ---------------------------------------------------------------------------

class OrganizationInvitation(models.Model):
    """
    Invite a user to join an organization with a specific role.
    Email can be for existing user or new signup.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="invitations",
    )
    email = models.EmailField(db_index=True)
    role = models.CharField(max_length=10, choices=OrganizationRole.choices, default=OrganizationRole.CLIENT)

    # Inviter
    invited_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="org_invitations",
    )

    # Token & expiry
    token = models.UUIDField(default=uuid.uuid4, unique=True, db_index=True)
    expires_at = models.DateTimeField()

    status = models.CharField(
        max_length=10, choices=InvitationStatus.choices, default=InvitationStatus.PENDING, db_index=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("organization invitation")
        verbose_name_plural = _("organization invitations")
        unique_together = [("organization", "email", "status")]  # one pending per (org, email)

    def __str__(self):
        return f"Invite {self.email} → {self.organization.name} ({self.role})"

    def is_expired(self) -> bool:
        return timezone.now() > self.expires_at

    def accept(self, user: User):
        """Accept invitation: create or activate membership."""
        membership, created = OrganizationMembership.objects.get_or_create(
            organization=self.organization,
            user=user,
            defaults={"role": self.role, "invited_by": self.invited_by, "invited_at": self.created_at},
        )
        if not created:
            membership.role = self.role
            membership.is_active = True
            membership.save()
        else:
            membership.activate()
        self.status = InvitationStatus.ACCEPTED
        self.save(update_fields=["status"])
        return membership


# ---------------------------------------------------------------------------
# 4. Billing Plan (pricing tier definition)
# ---------------------------------------------------------------------------

class BillingPlan(models.Model):
    """
    Pre‑defined plan (not per org, but referenced by Subscription).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    tier = models.CharField(max_length=20, choices=OrganizationTier.choices, unique=True)
    description = models.TextField(blank=True)

    # Pricing
    price_monthly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    price_yearly = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))

    # Limits
    max_users = models.PositiveIntegerField(default=10)
    max_peers = models.PositiveIntegerField(default=5)
    max_clients = models.PositiveIntegerField(default=50)
    storage_limit_mb = models.PositiveIntegerField(default=1000)

    # Included features (list of keys)
    included_features = models.JSONField(default=list, help_text=_("List of feature keys."))

    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("billing plan")
        verbose_name_plural = _("billing plans")
        ordering = ["price_monthly"]

    def __str__(self):
        return f"{self.name} (${self.price_monthly}/mo)"


# ---------------------------------------------------------------------------
# 5. Subscription (organization's current plan)
# ---------------------------------------------------------------------------

class Subscription(models.Model):
    """
    Active subscription for an organization, with billing period, start/end, and payment status.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.OneToOneField(
        Organization, on_delete=models.CASCADE, related_name="subscription",
    )
    plan = models.ForeignKey(BillingPlan, on_delete=models.PROTECT, related_name="subscriptions")
    billing_period = models.CharField(max_length=10, choices=BillingPeriod.choices, default=BillingPeriod.MONTHLY)
    status = models.CharField(max_length=15, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)

    # Dates
    start_date = models.DateTimeField()
    end_date = models.DateTimeField()
    cancel_at_period_end = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    # External payment IDs (e.g., Stripe subscription ID)
    provider = models.CharField(max_length=20, blank=True, choices=[("stripe", "Stripe"), ("paypal", "PayPal")])
    provider_subscription_id = models.CharField(max_length=255, blank=True)

    # Audit
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("subscription")
        verbose_name_plural = _("subscriptions")
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["end_date"]),
        ]

    def __str__(self):
        return f"{self.organization.name} – {self.plan.name} ({self.status})"

    @property
    def is_active(self):
        return self.status == PaymentStatus.PAID and self.end_date > timezone.now()


# ---------------------------------------------------------------------------
# 6. Invoice (billing history)
# ---------------------------------------------------------------------------

class Invoice(models.Model):
    """
    Billing invoice for an organization's subscription.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="invoices")
    subscription = models.ForeignKey(Subscription, on_delete=models.SET_NULL, null=True, related_name="invoices")
    invoice_number = models.CharField(max_length=100, unique=True)

    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="USD")
    status = models.CharField(max_length=15, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)

    # Dates
    issued_at = models.DateTimeField()
    due_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True, blank=True)

    # Payment details
    provider_invoice_id = models.CharField(max_length=255, blank=True)
    receipt_url = models.URLField(blank=True)

    items = models.JSONField(default=list, help_text=_("List of line items."))
    metadata = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("invoice")
        verbose_name_plural = _("invoices")
        ordering = ["-issued_at"]

    def __str__(self):
        return f"Invoice {self.invoice_number} – {self.organization.name} – {self.amount} {self.currency}"


# ---------------------------------------------------------------------------
# 7. Feature Flag (per‑organization override)
# ---------------------------------------------------------------------------

class OrganizationFeatureFlag(models.Model):
    """
    Enable/disable specific features for an organization.
    Overrides default plan features.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="feature_flags")
    feature_key = models.CharField(max_length=100, db_index=True)
    is_enabled = models.BooleanField(default=False)

    # Optional configuration JSON for the feature
    config = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("organization", "feature_key")]
        indexes = [
            models.Index(fields=["organization", "feature_key"]),
        ]

    def __str__(self):
        return f"{self.organization.name}: {self.feature_key}={self.is_enabled}"


# ---------------------------------------------------------------------------
# 8. Audit Log (organization‑level actions)
# ---------------------------------------------------------------------------

class OrganizationAuditLog(models.Model):
    """
    Immutable audit trail of all important actions within an organization.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="audit_logs")
    actor = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name="org_audit_actions")
    action = models.CharField(max_length=20, choices=AuditAction.choices)
    target_type = models.CharField(max_length=50, help_text=_("Model name, e.g., 'User', 'Membership'"))
    target_id = models.UUIDField(null=True, blank=True)
    old_value = models.JSONField(null=True, blank=True)
    new_value = models.JSONField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("organization audit log")
        verbose_name_plural = _("organization audit logs")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["organization", "created_at"]),
            models.Index(fields=["actor", "created_at"]),
            models.Index(fields=["target_type", "target_id"]),
        ]

    def __str__(self):
        return f"{self.action} by {self.actor_id} in {self.organization.name} @ {self.created_at}"


# ---------------------------------------------------------------------------
# 9. Organization Domain (for email‑based auto‑join)
# ---------------------------------------------------------------------------

class OrganizationDomain(models.Model):
    """
    Verified domain names belonging to an organization.
    Used to auto‑assign users to the correct org when they sign up with a corporate/uni email.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="domains")
    domain = models.CharField(max_length=255, unique=True, db_index=True)
    is_verified = models.BooleanField(default=False)
    verification_token = models.UUIDField(default=uuid.uuid4)
    verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("organization domain")
        verbose_name_plural = _("organization domains")

    def __str__(self):
        return f"{self.domain} → {self.organization.name}"