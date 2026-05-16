"""
organization/serializers/serializers.py

REST serializers for the organization app.

Design principles:
    - Separate serializers for list, detail, create, update where needed.
    - Nested representations for related models (e.g., memberships in org detail).
    - Role‑based field exposure (owners see more than members).
    - Validation for domain uniqueness, seat limits, expiration dates.
"""

from rest_framework import serializers
from django.utils import timezone
from django.core.validators import RegexValidator
from typing import Dict, Any, Optional

from organization.models import (
    Organization,
    OrganizationMembership,
    OrganizationInvitation,
    BillingPlan,
    Subscription,
    Invoice,
    OrganizationFeatureFlag,
    OrganizationAuditLog,
    OrganizationDomain,
    OrganizationTier,
    OrganizationRole,
    InvitationStatus,
    BillingPeriod,
    PaymentStatus,
    AuditAction,
)


# ---------------------------------------------------------------------------
# Organization serializers
# ---------------------------------------------------------------------------

class OrganizationListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for organization list views."""
    is_suspended = serializers.BooleanField(read_only=True)
    member_count = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = [
            "id", "slug", "name", "tier", "is_active", "is_suspended",
            "member_count", "created_at"
        ]
        read_only_fields = fields

    def get_member_count(self, obj: Organization) -> int:
        return obj.memberships.filter(is_active=True).count()


class OrganizationDetailSerializer(serializers.ModelSerializer):
    """Full organization detail, including nested memberships and feature flags."""
    is_suspended = serializers.BooleanField(read_only=True)
    members = serializers.SerializerMethodField()
    feature_flags = serializers.SerializerMethodField()
    subscription_info = serializers.SerializerMethodField()

    class Meta:
        model = Organization
        fields = [
            "id", "slug", "name", "legal_name", "email", "phone", "website",
            "address_line1", "address_line2", "city", "state", "postal_code", "country",
            "logo_url", "favicon_url", "primary_color", "secondary_color", "email_logo_url",
            "tier", "subscription_start", "subscription_end", "is_active", "is_suspended",
            "max_users", "max_peers", "max_clients", "storage_limit_mb", "features",
            "data_residency", "requires_consent", "consent_version",
            "members", "feature_flags", "subscription_info",
            "created_at", "updated_at"
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_members(self, obj: Organization):
        """Return active memberships with user email and role."""
        memberships = obj.memberships.filter(is_active=True).select_related("user")
        return OrganizationMembershipSerializer(memberships, many=True).data

    def get_feature_flags(self, obj: Organization):
        flags = obj.feature_flags.all()
        return OrganizationFeatureFlagSerializer(flags, many=True).data

    def get_subscription_info(self, obj: Organization):
        try:
            sub = obj.subscription
            return SubscriptionSerializer(sub).data
        except Subscription.DoesNotExist:
            return None


class OrganizationCreateSerializer(serializers.ModelSerializer):
    """Create a new organization (owner becomes the creator as owner role)."""
    class Meta:
        model = Organization
        fields = [
            "slug", "name", "legal_name", "email", "phone", "website",
            "address_line1", "address_line2", "city", "state", "postal_code", "country",
            "logo_url", "primary_color", "secondary_color",
        ]

    def validate_slug(self, value: str):
        if Organization.objects.filter(slug=value).exists():
            raise serializers.ValidationError("Organization with this slug already exists.")
        return value


class OrganizationUpdateSerializer(serializers.ModelSerializer):
    """Update existing organization (partial updates allowed)."""
    class Meta:
        model = Organization
        fields = [
            "name", "legal_name", "email", "phone", "website",
            "address_line1", "address_line2", "city", "state", "postal_code", "country",
            "logo_url", "favicon_url", "primary_color", "secondary_color", "email_logo_url",
            "data_residency", "requires_consent", "consent_version",
        ]


# ---------------------------------------------------------------------------
# Organization Membership serializers
# ---------------------------------------------------------------------------

class OrganizationMembershipSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    user_first_name = serializers.CharField(source="user.first_name", read_only=True)
    user_last_name = serializers.CharField(source="user.last_name", read_only=True)
    invited_by_email = serializers.EmailField(source="invited_by.email", read_only=True)

    class Meta:
        model = OrganizationMembership
        fields = [
            "id", "organization_id", "user_id", "user_email", "user_first_name", "user_last_name",
            "role", "is_active", "invited_by_email", "invited_at", "joined_at", "left_at",
            "created_at", "updated_at"
        ]
        read_only_fields = ["id", "invited_at", "joined_at", "left_at", "created_at", "updated_at"]


class OrganizationMembershipCreateSerializer(serializers.Serializer):
    """Add an existing user to an organization with a role."""
    user_id = serializers.UUIDField()
    role = serializers.ChoiceField(choices=OrganizationRole.choices)

    def validate_user_id(self, value):
        from users.models import User
        if not User.objects.filter(id=value).exists():
            raise serializers.ValidationError("User does not exist.")
        return value


class OrganizationMembershipUpdateSerializer(serializers.Serializer):
    """Change a user's role within an organization."""
    role = serializers.ChoiceField(choices=OrganizationRole.choices)


# ---------------------------------------------------------------------------
# Invitation serializers
# ---------------------------------------------------------------------------

class OrganizationInvitationSerializer(serializers.ModelSerializer):
    invited_by_email = serializers.EmailField(source="invited_by.email", read_only=True)
    is_expired = serializers.BooleanField(read_only=True)

    class Meta:
        model = OrganizationInvitation
        fields = [
            "id", "organization_id", "email", "role", "invited_by_email",
            "token", "expires_at", "is_expired", "status", "created_at"
        ]
        read_only_fields = ["id", "token", "created_at", "is_expired"]


class OrganizationInvitationCreateSerializer(serializers.Serializer):
    """Send an invitation to a user (by email) to join an organization."""
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=OrganizationRole.choices, default=OrganizationRole.CLIENT)

    def validate(self, attrs):
        email = attrs["email"]
        org = self.context["organization"]
        # Check if user already has an active membership
        from users.models import User
        user = User.objects.filter(email=email).first()
        if user:
            if OrganizationMembership.objects.filter(organization=org, user=user, is_active=True).exists():
                raise serializers.ValidationError({"email": "User is already a member of this organization."})
        # Check for pending invitation
        if OrganizationInvitation.objects.filter(
            organization=org, email=email, status=InvitationStatus.PENDING
        ).exists():
            raise serializers.ValidationError({"email": "An invitation is already pending for this email."})
        return attrs


class InvitationAcceptSerializer(serializers.Serializer):
    """Accept an invitation using the token."""
    token = serializers.UUIDField()


# ---------------------------------------------------------------------------
# Billing Plan serializers
# ---------------------------------------------------------------------------

class BillingPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingPlan
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]


# ---------------------------------------------------------------------------
# Subscription serializers
# ---------------------------------------------------------------------------

class SubscriptionSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source="plan.name", read_only=True)
    plan_tier = serializers.CharField(source="plan.tier", read_only=True)
    is_active = serializers.BooleanField(read_only=True)

    class Meta:
        model = Subscription
        fields = [
            "id", "organization_id", "plan_id", "plan_name", "plan_tier",
            "billing_period", "status", "start_date", "end_date",
            "cancel_at_period_end", "cancelled_at", "is_active",
            "created_at", "updated_at"
        ]
        read_only_fields = ["id", "created_at", "updated_at", "is_active"]


class SubscriptionCreateSerializer(serializers.Serializer):
    """Create a new subscription for an organization."""
    plan_id = serializers.UUIDField()
    billing_period = serializers.ChoiceField(choices=BillingPeriod.choices)
    start_date = serializers.DateTimeField(required=False)


# ---------------------------------------------------------------------------
# Invoice serializers
# ---------------------------------------------------------------------------

class InvoiceSerializer(serializers.ModelSerializer):
    organization_name = serializers.CharField(source="organization.name", read_only=True)

    class Meta:
        model = Invoice
        fields = "__all__"
        read_only_fields = ["id", "created_at"]


# ---------------------------------------------------------------------------
# Feature Flag serializers
# ---------------------------------------------------------------------------

class OrganizationFeatureFlagSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrganizationFeatureFlag
        fields = ["id", "feature_key", "is_enabled", "config", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class OrganizationFeatureFlagUpdateSerializer(serializers.Serializer):
    """Bulk update feature flags for an organization."""
    flags = serializers.DictField(child=serializers.BooleanField())


# ---------------------------------------------------------------------------
# Audit Log serializer (read‑only)
# ---------------------------------------------------------------------------

class OrganizationAuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)
    organization_name = serializers.CharField(source="organization.name", read_only=True)

    class Meta:
        model = OrganizationAuditLog
        fields = "__all__"
        read_only_fields = "__all__"


# ---------------------------------------------------------------------------
# Domain serializers
# ---------------------------------------------------------------------------

class OrganizationDomainSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrganizationDomain
        fields = ["id", "domain", "is_verified", "verified_at", "created_at"]
        read_only_fields = ["id", "verification_token", "verified_at", "created_at"]


class OrganizationDomainCreateSerializer(serializers.Serializer):
    """Add a domain for auto‑join."""
    domain = serializers.CharField(max_length=255)

    def validate_domain(self, value):
        value = value.lower().strip()
        if OrganizationDomain.objects.filter(domain=value).exists():
            raise serializers.ValidationError("Domain already registered.")
        return value


class OrganizationDomainVerifySerializer(serializers.Serializer):
    """Verify a domain by providing the token."""
    token = serializers.UUIDField()


# ---------------------------------------------------------------------------
# Dashboard summary serializers
# ---------------------------------------------------------------------------

class OrganizationDashboardSummarySerializer(serializers.Serializer):
    """Aggregated stats for an organization's dashboard."""
    total_members = serializers.IntegerField()
    total_peers = serializers.IntegerField()
    total_clients = serializers.IntegerField()
    active_sessions_30d = serializers.IntegerField()
    storage_used_mb = serializers.FloatField()
    storage_limit_mb = serializers.IntegerField()
    subscription_status = serializers.CharField()
    pending_invitations = serializers.IntegerField()
    recently_active = serializers.ListField(child=serializers.DictField())


# ---------------------------------------------------------------------------
# Utility: role‑based field exposure (for view layer)
# ---------------------------------------------------------------------------

class OrganizationRoleSerializerMixin:
    """Mixin to conditionally expose fields based on user role in the org."""
    def get_field_names(self, declared_fields, info):
        fields = super().get_field_names(declared_fields, info)
        request = self.context.get("request")
        if not request or not hasattr(request, "user"):
            return fields
        # Example: remove sensitive fields for non‑owners
        if not self._is_org_owner(request.user):
            sensitive = ["legal_name", "consent_version"]
            fields = [f for f in fields if f not in sensitive]
        return fields

    def _is_org_owner(self, user) -> bool:
        org = self.context.get("organization") or self.instance
        if org and hasattr(org, "memberships"):
            membership = org.memberships.filter(user=user, role=OrganizationRole.OWNER).first()
            return membership is not None
        return False