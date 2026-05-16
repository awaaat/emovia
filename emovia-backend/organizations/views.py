"""
organization/views/views.py

REST API endpoints for multi‑tenant organization management.

Endpoints:
    Organization:
        POST   /api/organizations/                           – create org
        GET    /api/organizations/                           – list user's orgs
        GET    /api/organizations/<slug>/                    – retrieve org
        PATCH  /api/organizations/<slug>/                    – update org

    Memberships:
        GET    /api/organizations/<slug>/members/            – list members
        POST   /api/organizations/<slug>/members/            – add member
        DELETE /api/organizations/<slug>/members/<user_id>/  – remove member
        PATCH  /api/organizations/<slug>/members/<user_id>/  – change role

    Invitations:
        POST   /api/organizations/<slug>/invitations/        – create invitation
        GET    /api/organizations/<slug>/invitations/        – list invitations
        DELETE /api/organizations/<slug>/invitations/<id>/   – cancel invitation
        POST   /api/organizations/invitations/accept/        – accept invitation (public)

    Subscription:
        GET    /api/organizations/<slug>/subscription/       – get subscription
        POST   /api/organizations/<slug>/subscription/       – create/update subscription
        POST   /api/organizations/<slug>/subscription/cancel/ – cancel subscription

    Feature Flags:
        GET    /api/organizations/<slug>/features/           – list feature flags
        PATCH  /api/organizations/<slug>/features/           – bulk update

    Domains:
        GET    /api/organizations/<slug>/domains/            – list domains
        POST   /api/organizations/<slug>/domains/            – add domain
        POST   /api/organizations/<slug>/domains/<id>/verify/ – verify domain

    Audit Logs:
        GET    /api/organizations/<slug>/audit-logs/         – list audit logs

    Dashboard:
        GET    /api/organizations/<slug>/dashboard/          – summary stats

All endpoints require authentication and appropriate org role permissions.
"""

from __future__ import annotations

import logging
from uuid import UUID
from typing import Optional

from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.pagination import PageNumberPagination

from organization.models import (
    Organization,
    OrganizationMembership,
    OrganizationInvitation,
    Subscription,
    OrganizationFeatureFlag,
    OrganizationDomain,
    OrganizationAuditLog,
    OrganizationRole,
    InvitationStatus,
)
from organization.serializers import (
    OrganizationListSerializer,
    OrganizationDetailSerializer,
    OrganizationCreateSerializer,
    OrganizationUpdateSerializer,
    OrganizationMembershipSerializer,
    OrganizationMembershipCreateSerializer,
    OrganizationMembershipUpdateSerializer,
    OrganizationInvitationSerializer,
    OrganizationInvitationCreateSerializer,
    InvitationAcceptSerializer,
    SubscriptionSerializer,
    SubscriptionCreateSerializer,
    OrganizationFeatureFlagSerializer,
    OrganizationFeatureFlagUpdateSerializer,
    OrganizationDomainSerializer,
    OrganizationDomainCreateSerializer,
    OrganizationDomainVerifySerializer,
    OrganizationAuditLogSerializer,
    OrganizationDashboardSummarySerializer,
)
from organization.services.org_service import (
    create_organization,
    update_organization,
    add_member,
    remove_member,
    change_role,
    create_invitation,
    accept_invitation,
    cancel_invitation,
    get_user_organizations,
    get_org_members,
    update_subscription,
    cancel_subscription,
    get_feature_flag,
    set_feature_flags,
    add_domain,
    verify_domain,
    get_dashboard_summary,
    _check_org_permission,  # internal, but used in views
)
from users.permissions import IsActiveUser

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------
class OrganizationPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ---------------------------------------------------------------------------
# Helper: resolve org from slug
# ---------------------------------------------------------------------------
def _get_org_from_slug(slug: str, user) -> Organization:
    """Retrieve organization by slug and verify user is a member."""
    try:
        org = Organization.objects.get(slug=slug, deleted_at__isnull=True)
    except Organization.DoesNotExist:
        raise NotFound("Organization not found.")
    # Check membership
    if not org.memberships.filter(user=user, is_active=True).exists():
        raise PermissionDenied("You are not a member of this organization.")
    return org


# ---------------------------------------------------------------------------
# Organization ViewSet
# ---------------------------------------------------------------------------
class OrganizationViewSet(viewsets.GenericViewSet):
    """
    CRUD for organizations. List returns user's orgs; detail requires membership.
    """
    permission_classes = [IsAuthenticated, IsActiveUser]
    lookup_field = "slug"
    lookup_value_regex = "[a-z0-9-]+"

    def get_queryset(self):
        return get_user_organizations(self.request.user)

    def list(self, request):
        qs = self.get_queryset()
        paginator = OrganizationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = OrganizationListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def create(self, request):
        serializer = OrganizationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        org = create_organization(request.user, serializer.validated_data)
        return Response(OrganizationDetailSerializer(org).data, status=status.HTTP_201_CREATED)

    def retrieve(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationDetailSerializer(org, context={"request": request})
        return Response(serializer.data)

    def update(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_organization(org, request.user, serializer.validated_data)
        return Response(OrganizationDetailSerializer(updated).data)

    # ------------------------------------------------------------------
    # Memberships
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="members", url_name="members")
    def list_members(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        role_filter = request.query_params.get("role")
        qs = get_org_members(org, role_filter)
        paginator = OrganizationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = OrganizationMembershipSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @list_members.mapping.post
    def add_member(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationMembershipCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = add_member(
            org, request.user,
            user_id=serializer.validated_data["user_id"],
            role=serializer.validated_data["role"],
        )
        return Response(OrganizationMembershipSerializer(membership).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path="members/(?P<user_id>[^/.]+)", url_name="remove_member")
    def remove_member(self, request, slug: str, user_id: str):
        org = _get_org_from_slug(slug, request.user)
        remove_member(org, request.user, UUID(user_id))
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["patch"], url_path="members/(?P<user_id>[^/.]+)", url_name="change_role")
    def change_member_role(self, request, slug: str, user_id: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationMembershipUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = change_role(org, request.user, UUID(user_id), serializer.validated_data["role"])
        return Response(OrganizationMembershipSerializer(membership).data)

    # ------------------------------------------------------------------
    # Invitations
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="invitations", url_name="invitations")
    def list_invitations(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        qs = org.invitations.filter(status=InvitationStatus.PENDING).order_by("-created_at")
        paginator = OrganizationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = OrganizationInvitationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    @list_invitations.mapping.post
    def create_invitation(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationInvitationCreateSerializer(
            data=request.data, context={"organization": org}
        )
        serializer.is_valid(raise_exception=True)
        invitation = create_invitation(
            org, request.user,
            email=serializer.validated_data["email"],
            role=serializer.validated_data["role"],
        )
        return Response(OrganizationInvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["delete"], url_path="invitations/(?P<invitation_id>[^/.]+)", url_name="cancel_invitation")
    def cancel_invitation(self, request, slug: str, invitation_id: str):
        org = _get_org_from_slug(slug, request.user)
        try:
            invitation = org.invitations.get(id=invitation_id, status=InvitationStatus.PENDING)
        except OrganizationInvitation.DoesNotExist:
            return Response({"detail": "Invitation not found."}, status=status.HTTP_404_NOT_FOUND)
        cancel_invitation(invitation, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    # ------------------------------------------------------------------
    # Subscription
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="subscription", url_name="subscription")
    def get_subscription(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        try:
            sub = org.subscription
            serializer = SubscriptionSerializer(sub)
            return Response(serializer.data)
        except Subscription.DoesNotExist:
            return Response({"detail": "No active subscription."}, status=status.HTTP_404_NOT_FOUND)

    @get_subscription.mapping.post
    def update_subscription(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = SubscriptionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sub = update_subscription(
            org, request.user,
            plan_id=serializer.validated_data["plan_id"],
            billing_period=serializer.validated_data["billing_period"],
            start_date=serializer.validated_data.get("start_date"),
        )
        return Response(SubscriptionSerializer(sub).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["post"], url_path="subscription/cancel", url_name="cancel_subscription")
    def cancel_subscription(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        cancel_immediately = request.data.get("cancel_immediately", False)
        sub = cancel_subscription(org, request.user, cancel_immediately)
        return Response(SubscriptionSerializer(sub).data)

    # ------------------------------------------------------------------
    # Feature Flags
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="features", url_name="features")
    def list_features(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        flags = org.feature_flags.all()
        serializer = OrganizationFeatureFlagSerializer(flags, many=True)
        return Response(serializer.data)

    @list_features.mapping.patch
    def update_features(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationFeatureFlagUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        set_feature_flags(org, request.user, serializer.validated_data["flags"])
        return Response({"detail": "Feature flags updated."})

    # ------------------------------------------------------------------
    # Domains
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="domains", url_name="domains")
    def list_domains(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        qs = org.domains.all()
        serializer = OrganizationDomainSerializer(qs, many=True)
        return Response(serializer.data)

    @list_domains.mapping.post
    def add_domain(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        serializer = OrganizationDomainCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        domain_obj = add_domain(org, request.user, serializer.validated_data["domain"])
        return Response(OrganizationDomainSerializer(domain_obj).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="domains/(?P<domain_id>[^/.]+)/verify", url_name="verify_domain")
    def verify_domain(self, request, slug: str, domain_id: str):
        org = _get_org_from_slug(slug, request.user)
        try:
            domain_obj = org.domains.get(id=domain_id, is_verified=False)
        except OrganizationDomain.DoesNotExist:
            return Response({"detail": "Domain not found or already verified."}, status=status.HTTP_404_NOT_FOUND)
        serializer = OrganizationDomainVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        verified = verify_domain(org, domain_obj.domain, serializer.validated_data["token"])
        return Response(OrganizationDomainSerializer(verified).data)

    # ------------------------------------------------------------------
    # Audit Logs
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="audit-logs", url_name="audit_logs")
    def list_audit_logs(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        qs = org.audit_logs.order_by("-created_at")
        paginator = OrganizationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = OrganizationAuditLogSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    # ------------------------------------------------------------------
    # Dashboard Summary
    # ------------------------------------------------------------------
    @action(detail=True, methods=["get"], url_path="dashboard", url_name="dashboard")
    def dashboard(self, request, slug: str):
        org = _get_org_from_slug(slug, request.user)
        summary = get_dashboard_summary(org)
        serializer = OrganizationDashboardSummarySerializer(summary)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Public endpoint: Accept invitation (no auth required)
# ---------------------------------------------------------------------------
class AcceptInvitationView(APIView):
    permission_classes = []  # public

    def post(self, request):
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]
        # User may be authenticated or not; if not, they must sign up first.
        # For now, we require authentication (the user must be logged in to accept).
        if not request.user.is_authenticated:
            return Response(
                {"detail": "You must be logged in to accept an invitation."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        membership = accept_invitation(token, request.user)
        return Response(
            {"detail": "Invitation accepted.", "organization_id": str(membership.organization_id)},
            status=status.HTTP_200_OK,
        )