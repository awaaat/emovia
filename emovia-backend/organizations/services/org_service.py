"""
organization/services/org_service.py

Core service layer for multi‑tenant organization management.

All organization writes go through this service to ensure:
    - Data isolation (queries always scoped to org)
    - Seat limit enforcement (max_users, max_peers, max_clients)
    - Invitation flow (create, accept, expire)
    - Subscription & billing logic
    - Feature flag evaluation
    - Audit logging of all actions

Entry points:
    - create_organization(owner, data) -> Organization
    - update_organization(org, data, actor) -> Organization
    - add_member(org, actor, user_id, role) -> OrganizationMembership
    - remove_member(org, actor, user_id) -> None
    - change_role(org, actor, user_id, new_role) -> OrganizationMembership
    - create_invitation(org, invited_by, email, role) -> OrganizationInvitation
    - accept_invitation(token, user) -> OrganizationMembership
    - cancel_invitation(invitation, actor) -> None
    - get_user_organizations(user) -> QuerySet
    - get_org_members(org, role_filter) -> QuerySet
    - update_subscription(org, plan_id, period, actor) -> Subscription
    - cancel_subscription(org, actor) -> Subscription
    - get_feature_flag(org, feature_key) -> bool
    - set_feature_flags(org, flags, actor) -> None
    - verify_domain(org, domain, token) -> OrganizationDomain
    - get_org_by_domain(domain) -> Organization | None
    - check_seat_availability(org, role) -> bool
    - get_dashboard_summary(org) -> dict
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Optional, List, Dict, Any, Tuple
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound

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

from users.models import User

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
DEFAULT_INVITATION_EXPIRY_DAYS = getattr(settings, "ORG_INVITATION_EXPIRY_DAYS", 7)
DEFAULT_FREE_TIER_LIMITS = {
    "max_users": 10,
    "max_peers": 5,
    "max_clients": 50,
    "storage_limit_mb": 1000,
}


# ---------------------------------------------------------------------------
# Helper: Audit logging
# ---------------------------------------------------------------------------
def _log_audit(
    organization: Organization,
    actor: Optional[User],
    action: str,
    target_type: str,
    target_id: Optional[uuid.UUID] = None,
    old_value: Optional[Dict] = None,
    new_value: Optional[Dict] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> None:
    """Create an audit log entry."""
    OrganizationAuditLog.objects.create(
        organization=organization,
        actor=actor,
        action=action,
        target_type=target_type,
        target_id=target_id,
        old_value=old_value,
        new_value=new_value,
        ip_address=ip_address,
        user_agent=user_agent,
    )


# ---------------------------------------------------------------------------
# Helper: Seat limit enforcement
# ---------------------------------------------------------------------------
def _check_seat_availability(org: Organization, role: str) -> bool:
    """Check if adding a member with given role would exceed limits."""
    current_counts = org.memberships.filter(is_active=True).aggregate(
        total=Count("id"),
        peers=Count("id", filter=Q(role=OrganizationRole.PEER)),
        clients=Count("id", filter=Q(role=OrganizationRole.CLIENT)),
    )
    total = current_counts["total"] or 0
    peers = current_counts["peers"] or 0
    clients = current_counts["clients"] or 0

    if total >= org.max_users:
        return False
    if role == OrganizationRole.PEER and peers >= org.max_peers:
        return False
    if role == OrganizationRole.CLIENT and clients >= org.max_clients:
        return False
    return True


def _enforce_seat_limit(org: Organization, role: str) -> None:
    """Raise ValidationError if limit exceeded."""
    if not _check_seat_availability(org, role):
        raise ValidationError(
            f"Organization seat limit reached. Max users: {org.max_users}, "
            f"peers: {org.max_peers}, clients: {org.max_clients}."
        )


# ---------------------------------------------------------------------------
# Organization CRUD
# ---------------------------------------------------------------------------
@transaction.atomic
def create_organization(owner: User, data: Dict[str, Any]) -> Organization:
    """
    Create a new organization. The creator becomes the owner.
    """
    # Create org
    org = Organization.objects.create(
        slug=data["slug"],
        name=data["name"],
        legal_name=data.get("legal_name", ""),
        email=data.get("email", ""),
        phone=data.get("phone", ""),
        website=data.get("website", ""),
        address_line1=data.get("address_line1", ""),
        address_line2=data.get("address_line2", ""),
        city=data.get("city", ""),
        state=data.get("state", ""),
        postal_code=data.get("postal_code", ""),
        country=data.get("country", ""),
        logo_url=data.get("logo_url", ""),
        primary_color=data.get("primary_color", "#6C63FF"),
        secondary_color=data.get("secondary_color", "#4CAF50"),
        tier=OrganizationTier.FREE,
        max_users=DEFAULT_FREE_TIER_LIMITS["max_users"],
        max_peers=DEFAULT_FREE_TIER_LIMITS["max_peers"],
        max_clients=DEFAULT_FREE_TIER_LIMITS["max_clients"],
        storage_limit_mb=DEFAULT_FREE_TIER_LIMITS["storage_limit_mb"],
    )

    # Create owner membership
    membership = OrganizationMembership.objects.create(
        organization=org,
        user=owner,
        role=OrganizationRole.OWNER,
        is_active=True,
        joined_at=timezone.now(),
    )

    _log_audit(
        organization=org,
        actor=owner,
        action=AuditAction.CREATE,
        target_type="Organization",
        target_id=org.id,
        new_value={"name": org.name, "slug": org.slug},
    )

    logger.info(f"Organization {org.slug} created by user {owner.id}")
    return org


@transaction.atomic
def update_organization(org: Organization, actor: User, data: Dict[str, Any]) -> Organization:
    """
    Update organization details. Actor must be owner or admin.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])

    old_values = {field: getattr(org, field) for field in data.keys() if hasattr(org, field)}
    for field, value in data.items():
        if hasattr(org, field):
            setattr(org, field, value)
    org.save()

    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.UPDATE,
        target_type="Organization",
        target_id=org.id,
        old_value=old_values,
        new_value=data,
    )
    return org


def _check_org_permission(org: Organization, user: User, allowed_roles: List[str]) -> None:
    """Raise PermissionDenied if user lacks required role in org."""
    membership = org.memberships.filter(user=user, is_active=True).first()
    if not membership or membership.role not in allowed_roles:
        raise PermissionDenied("You do not have permission to perform this action.")


# ---------------------------------------------------------------------------
# Membership management
# ---------------------------------------------------------------------------
@transaction.atomic
def add_member(
    org: Organization,
    actor: User,
    user_id: uuid.UUID,
    role: str,
    invited_by: Optional[User] = None,
) -> OrganizationMembership:
    """
    Add an existing user to the organization. Actor must be admin or owner.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])
    _enforce_seat_limit(org, role)

    try:
        user = User.objects.get(id=user_id)
    except User.DoesNotExist:
        raise ValidationError({"user_id": "User not found."})

    membership, created = OrganizationMembership.objects.get_or_create(
        organization=org,
        user=user,
        defaults={
            "role": role,
            "is_active": True,
            "invited_by": invited_by or actor,
            "invited_at": timezone.now(),
            "joined_at": timezone.now(),
        },
    )
    if not created and not membership.is_active:
        membership.is_active = True
        membership.joined_at = timezone.now()
        membership.role = role
        membership.save()
    elif not created and membership.is_active:
        raise ValidationError({"user_id": "User is already a member of this organization."})

    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.CREATE if created else AuditAction.UPDATE,
        target_type="OrganizationMembership",
        target_id=membership.id,
        new_value={"user_id": str(user.id), "role": role},
    )
    return membership


@transaction.atomic
def remove_member(org: Organization, actor: User, user_id: uuid.UUID) -> None:
    """
    Remove a member from the organization. Actor must be owner/admin.
    Cannot remove the last owner.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])

    try:
        membership = org.memberships.get(user_id=user_id, is_active=True)
    except OrganizationMembership.DoesNotExist:
        raise ValidationError({"user_id": "User is not an active member."})

    # Prevent removing the only owner
    if membership.role == OrganizationRole.OWNER:
        owner_count = org.memberships.filter(role=OrganizationRole.OWNER, is_active=True).count()
        if owner_count <= 1:
            raise ValidationError("Cannot remove the only owner of the organization.")

    membership.deactivate()
    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.DELETE,
        target_type="OrganizationMembership",
        target_id=membership.id,
        old_value={"user_id": str(user_id), "role": membership.role},
    )


@transaction.atomic
def change_role(org: Organization, actor: User, user_id: uuid.UUID, new_role: str) -> OrganizationMembership:
    """
    Change a member's role. Actor must be owner or admin.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])

    try:
        membership = org.memberships.get(user_id=user_id, is_active=True)
    except OrganizationMembership.DoesNotExist:
        raise ValidationError({"user_id": "User is not an active member."})

    old_role = membership.role
    membership.role = new_role
    membership.save()

    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.ROLE_CHANGE,
        target_type="OrganizationMembership",
        target_id=membership.id,
        old_value={"role": old_role},
        new_value={"role": new_role},
    )
    return membership


# ---------------------------------------------------------------------------
# Invitation management
# ---------------------------------------------------------------------------
@transaction.atomic
def create_invitation(
    org: Organization,
    invited_by: User,
    email: str,
    role: str,
    expiry_days: int = DEFAULT_INVITATION_EXPIRY_DAYS,
) -> OrganizationInvitation:
    """
    Create an invitation for a user to join the organization.
    Actor must have admin/owner permissions.
    """
    _check_org_permission(org, invited_by, [OrganizationRole.OWNER, OrganizationRole.ADMIN])
    _enforce_seat_limit(org, role)  # Check seat availability before inviting

    expires_at = timezone.now() + timedelta(days=expiry_days)
    invitation = OrganizationInvitation.objects.create(
        organization=org,
        email=email.lower(),
        role=role,
        invited_by=invited_by,
        expires_at=expires_at,
    )
    _log_audit(
        organization=org,
        actor=invited_by,
        action=AuditAction.INVITE,
        target_type="OrganizationInvitation",
        target_id=invitation.id,
        new_value={"email": email, "role": role},
    )
    return invitation


@transaction.atomic
def accept_invitation(token: uuid.UUID, user: User) -> OrganizationMembership:
    """
    Accept an invitation. Creates or activates membership.
    """
    try:
        invitation = OrganizationInvitation.objects.select_for_update().get(
            token=token, status=InvitationStatus.PENDING
        )
    except OrganizationInvitation.DoesNotExist:
        raise ValidationError({"token": "Invalid or already used invitation."})

    if invitation.is_expired():
        invitation.status = InvitationStatus.EXPIRED
        invitation.save()
        raise ValidationError({"token": "Invitation has expired."})

    org = invitation.organization
    role = invitation.role

    # Check seat availability again (may have changed since invitation)
    if not _check_seat_availability(org, role):
        raise ValidationError("Organization has reached its seat limit. Please contact an admin.")

    membership, created = OrganizationMembership.objects.get_or_create(
        organization=org,
        user=user,
        defaults={
            "role": role,
            "is_active": True,
            "invited_by": invitation.invited_by,
            "invited_at": invitation.created_at,
            "joined_at": timezone.now(),
        },
    )
    if not created:
        membership.is_active = True
        membership.role = role
        membership.joined_at = timezone.now()
        membership.save()

    invitation.status = InvitationStatus.ACCEPTED
    invitation.save()

    _log_audit(
        organization=org,
        actor=user,
        action=AuditAction.JOIN,
        target_type="OrganizationMembership",
        target_id=membership.id,
        new_value={"role": role},
    )
    return membership


def cancel_invitation(invitation: OrganizationInvitation, actor: User) -> None:
    """
    Cancel a pending invitation. Actor must be admin/owner or the inviter.
    """
    org = invitation.organization
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])
    if invitation.status != InvitationStatus.PENDING:
        raise ValidationError("Invitation is not pending.")
    invitation.status = InvitationStatus.CANCELLED
    invitation.save()
    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.DELETE,
        target_type="OrganizationInvitation",
        target_id=invitation.id,
    )


# ---------------------------------------------------------------------------
# Query helpers
# ---------------------------------------------------------------------------
def get_user_organizations(user: User) -> list[Organization]:
    """Return all organizations the user is an active member of."""
    memberships = user.organization_memberships.filter(is_active=True).select_related("organization")
    return [m.organization for m in memberships]


def get_org_members(org: Organization, role_filter: Optional[str] = None):
    """Return active memberships, optionally filtered by role."""
    qs = org.memberships.filter(is_active=True).select_related("user")
    if role_filter:
        qs = qs.filter(role=role_filter)
    return qs


def get_org_by_domain(domain: str) -> Optional[Organization]:
    """Look up organization by verified domain (for auto‑join on signup)."""
    domain_obj = OrganizationDomain.objects.filter(
        domain=domain.lower(), is_verified=True
    ).first()
    return domain_obj.organization if domain_obj else None


# ---------------------------------------------------------------------------
# Subscription management
# ---------------------------------------------------------------------------
@transaction.atomic
def update_subscription(
    org: Organization,
    actor: User,
    plan_id: uuid.UUID,
    billing_period: str,
    start_date: Optional[timezone.datetime] = None,
) -> Subscription:
    """
    Create or update an organization's subscription. Actor must be owner.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER])

    try:
        plan = BillingPlan.objects.get(id=plan_id, is_active=True)
    except BillingPlan.DoesNotExist:
        raise ValidationError({"plan_id": "Invalid plan."})

    start = start_date or timezone.now()
    if billing_period == BillingPeriod.MONTHLY:
        end = start + timedelta(days=30)
        price = plan.price_monthly
    else:
        end = start + timedelta(days=365)
        price = plan.price_yearly

    subscription, created = Subscription.objects.update_or_create(
        organization=org,
        defaults={
            "plan": plan,
            "billing_period": billing_period,
            "start_date": start,
            "end_date": end,
            "status": PaymentStatus.PENDING,
        },
    )

    # Update organization tier and limits from plan
    org.tier = plan.tier
    org.max_users = plan.max_users
    org.max_peers = plan.max_peers
    org.max_clients = plan.max_clients
    org.storage_limit_mb = plan.storage_limit_mb
    org.subscription_start = start
    org.subscription_end = end
    org.save()

    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.SUBSCRIPTION_CHANGE,
        target_type="Subscription",
        target_id=subscription.id,
        new_value={"plan": plan.name, "billing_period": billing_period},
    )
    return subscription


@transaction.atomic
def cancel_subscription(org: Organization, actor: User, cancel_immediately: bool = False) -> Subscription:
    """
    Cancel an active subscription. If cancel_immediately, end subscription now.
    Otherwise, cancel at period end.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER])

    try:
        subscription = org.subscription
    except Subscription.DoesNotExist:
        raise ValidationError("No active subscription to cancel.")

    if cancel_immediately:
        subscription.status = PaymentStatus.PENDING  # or cancelled
        subscription.end_date = timezone.now()
        subscription.cancelled_at = timezone.now()
        subscription.cancel_at_period_end = False
        org.subscription_end = timezone.now()
        org.tier = OrganizationTier.FREE
        org.max_users = DEFAULT_FREE_TIER_LIMITS["max_users"]
        org.max_peers = DEFAULT_FREE_TIER_LIMITS["max_peers"]
        org.max_clients = DEFAULT_FREE_TIER_LIMITS["max_clients"]
        org.save()
    else:
        subscription.cancel_at_period_end = True
        subscription.cancelled_at = timezone.now()
    subscription.save()

    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.UPDATE,
        target_type="Subscription",
        target_id=subscription.id,
        new_value={"cancel_at_period_end": subscription.cancel_at_period_end},
    )
    return subscription


# ---------------------------------------------------------------------------
# Feature flags
# ---------------------------------------------------------------------------
def get_feature_flag(org: Organization, feature_key: str) -> bool:
    """
    Evaluate a feature flag for an organization.
    Checks org‑specific override; falls back to plan defaults.
    """
    try:
        flag = org.feature_flags.get(feature_key=feature_key)
        return flag.is_enabled
    except OrganizationFeatureFlag.DoesNotExist:
        # Fall back to plan's included features
        try:
            sub = org.subscription
            plan_features = sub.plan.included_features if sub.plan else []
            return feature_key in plan_features
        except Subscription.DoesNotExist:
            return False


@transaction.atomic
def set_feature_flags(org: Organization, actor: User, flags: Dict[str, bool]) -> None:
    """
    Bulk upsert feature flags for an organization. Actor must be owner or admin.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])

    for feature_key, is_enabled in flags.items():
        OrganizationFeatureFlag.objects.update_or_create(
            organization=org,
            feature_key=feature_key,
            defaults={"is_enabled": is_enabled},
        )
    _log_audit(
        organization=org,
        actor=actor,
        action=AuditAction.SETTING_CHANGE,
        target_type="Organization",
        target_id=org.id,
        new_value={"feature_flags": flags},
    )


# ---------------------------------------------------------------------------
# Domain management
# ---------------------------------------------------------------------------
@transaction.atomic
def add_domain(org: Organization, actor: User, domain: str) -> OrganizationDomain:
    """
    Add an unverified domain to an organization. Actor must be owner/admin.
    """
    _check_org_permission(org, actor, [OrganizationRole.OWNER, OrganizationRole.ADMIN])
    domain_obj = OrganizationDomain.objects.create(
        organization=org,
        domain=domain.lower(),
        is_verified=False,
    )
    return domain_obj


def verify_domain(org: Organization, domain: str, token: uuid.UUID) -> OrganizationDomain:
    """
    Verify a domain using the verification token.
    """
    try:
        domain_obj = OrganizationDomain.objects.get(
            organization=org, domain=domain.lower(), verification_token=token, is_verified=False
        )
    except OrganizationDomain.DoesNotExist:
        raise ValidationError({"token": "Invalid verification token or domain already verified."})

    domain_obj.is_verified = True
    domain_obj.verified_at = timezone.now()
    domain_obj.save()
    return domain_obj


# ---------------------------------------------------------------------------
# Dashboard summary
# ---------------------------------------------------------------------------
def get_dashboard_summary(org: Organization) -> Dict[str, Any]:
    """
    Return aggregated statistics for the organization's dashboard.
    """
    from django.db.models import Sum, Avg
    from analytics.models import SessionAnalytics  # if available

    memberships = org.memberships.filter(is_active=True)
    total_members = memberships.count()
    total_peers = memberships.filter(role=OrganizationRole.PEER).count()
    total_clients = memberships.filter(role=OrganizationRole.CLIENT).count()

    # Session stats (last 30 days)
    thirty_days_ago = timezone.now() - timedelta(days=30)
    active_sessions = SessionAnalytics.objects.filter(
        Q(client__in=memberships.values("user")) | Q(peer__in=memberships.values("user")),
        session_started_at__gte=thirty_days_ago,
    ).count() if 'SessionAnalytics' in locals() else 0

    pending_invitations = org.invitations.filter(status=InvitationStatus.PENDING).count()

    # Storage estimate (simplified – could be sum of media file sizes)
    storage_used_mb = 0  # placeholder

    recently_active = []
    # Get recently active users (last session in last 7 days)
    if 'SessionAnalytics' in locals():
        recent_sessions = SessionAnalytics.objects.filter(
            Q(client__in=memberships.values("user")) | Q(peer__in=memberships.values("user")),
            session_ended_at__gte=timezone.now() - timedelta(days=7),
        ).values("client__email", "peer__email").distinct()[:10]
        recently_active = list(recent_sessions)

    return {
        "total_members": total_members,
        "total_peers": total_peers,
        "total_clients": total_clients,
        "active_sessions_30d": active_sessions,
        "storage_used_mb": storage_used_mb,
        "storage_limit_mb": org.storage_limit_mb,
        "subscription_status": "active" if org.subscription_end and org.subscription_end > timezone.now() else "inactive",
        "pending_invitations": pending_invitations,
        "recently_active": recently_active,
    }


# ---------------------------------------------------------------------------
# Seat check (public helper)
# ---------------------------------------------------------------------------
def check_seat_availability(org: Organization, role: str) -> bool:
    """Public wrapper for seat limit check."""
    return _check_seat_availability(org, role)