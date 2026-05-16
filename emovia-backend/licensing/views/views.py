"""
licensing/views/views.py

REST API endpoints for license management.

Access:
    - Admin endpoints (create, update, revoke, list, dashboard) require IsAdminUser.
    - Activation endpoints (activate, deactivate, heartbeat) are public (clients).
    - License validation endpoint is public for API gateways.

Endpoints:
    Admin:
        GET    /api/licensing/admin/products/                 – list products
        POST   /api/licensing/admin/products/                 – create product
        GET    /api/licensing/admin/licenses/                 – list licenses
        POST   /api/licensing/admin/licenses/                 – create license
        GET    /api/licensing/admin/licenses/<id>/            – get license detail
        PATCH  /api/licensing/admin/licenses/<id>/            – update license
        POST   /api/licensing/admin/licenses/<id>/renew/      – renew license
        POST   /api/licensing/admin/licenses/<id>/suspend/    – suspend license
        POST   /api/licensing/admin/licenses/<id>/revoke/     – revoke license
        GET    /api/licensing/admin/activations/              – list activations
        GET    /api/licensing/admin/dashboard/                – summary stats

    Client (public):
        POST   /api/licensing/activate/                       – activate license (client)
        POST   /api/licensing/deactivate/                     – deactivate license (client)
        POST   /api/licensing/heartbeat/                      – update heartbeat (client)
        POST   /api/licensing/validate/                       – validate license (public)

    Offline activation:
        POST   /api/licensing/offline/request/                – generate request (client)
        POST   /api/licensing/offline/process/                – process request (admin)
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import IsAdminUser, IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet
from rest_framework.pagination import PageNumberPagination

from licensing.models import Product, License, LicenseActivation
from licensing.serializers import (
    ProductSerializer,
    ProductListSerializer,
    ProductCreateSerializer,
    LicenseSerializer,
    LicenseListSerializer,
    LicenseCreateSerializer,
    LicenseUpdateSerializer,
    LicenseRenewSerializer,
    LicenseActivationSerializer,
    LicenseActivationCreateSerializer,
    LicenseActivationDeactivateSerializer,
    LicenseActivationHeartbeatSerializer,
    LicenseDashboardSummarySerializer,
    OfflineActivationRequestSerializer,
    OfflineActivationResponseSerializer,
)
from licensing.services.licensing_service import (
    create_license,
    update_license,
    renew_license,
    suspend_license,
    revoke_license,
    activate_license,
    deactivate_license,
    license_heartbeat,
    validate_license,
    get_license_dashboard_summary,
    process_offline_activation,
    generate_offline_activation_request,
)
from users.permissions import IsAdminUser as IsAdmin

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------
class LicensingPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


# ---------------------------------------------------------------------------
# Product ViewSet (admin only)
# ---------------------------------------------------------------------------
class ProductViewSet(ModelViewSet):
    """
    CRUD for products. Admin only.
    """
    permission_classes = [IsAdmin]
    pagination_class = LicensingPagination
    lookup_field = "id"

    def get_queryset(self):
        return Product.objects.filter(is_active=True)

    def get_serializer_class(self):
        if self.action == "list":
            return ProductListSerializer
        if self.action == "create":
            return ProductCreateSerializer
        return ProductSerializer


# ---------------------------------------------------------------------------
# License ViewSet (admin only)
# ---------------------------------------------------------------------------
class LicenseViewSet(ModelViewSet):
    """
    CRUD and management for licenses. Admin only.
    """
    permission_classes = [IsAdmin]
    pagination_class = LicensingPagination
    lookup_field = "id"

    def get_queryset(self):
        return License.objects.filter(deleted_at__isnull=True).select_related("product")

    def get_serializer_class(self):
        if self.action == "list":
            return LicenseListSerializer
        if self.action == "create":
            return LicenseCreateSerializer
        if self.action == "update" or self.action == "partial_update":
            return LicenseUpdateSerializer
        return LicenseSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        license = create_license(
            product_id=serializer.validated_data["product"],
            customer_name=serializer.validated_data["customer_name"],
            customer_email=serializer.validated_data["customer_email"],
            license_type=serializer.validated_data["license_type"],
            valid_from=serializer.validated_data.get("valid_from"),
            valid_until=serializer.validated_data.get("valid_until"),
            max_users=serializer.validated_data.get("max_users"),
            max_peers=serializer.validated_data.get("max_peers"),
            max_clients=serializer.validated_data.get("max_clients"),
            max_storage_gb=serializer.validated_data.get("max_storage_gb"),
            max_activations=serializer.validated_data.get("max_activations"),
            enabled_features=serializer.validated_data.get("enabled_features"),
            metadata=serializer.validated_data.get("metadata"),
            actor=request.user,
        )
        return Response(LicenseSerializer(license).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="renew", url_name="renew")
    def renew(self, request, id: UUID):
        license = self.get_object()
        serializer = LicenseRenewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = renew_license(
            license,
            valid_until=serializer.validated_data["valid_until"],
            actor=request.user,
            notes=serializer.validated_data.get("notes", ""),
        )
        return Response(LicenseSerializer(updated).data)

    @action(detail=True, methods=["post"], url_path="suspend", url_name="suspend")
    def suspend(self, request, id: UUID):
        license = self.get_object()
        reason = request.data.get("reason", "")
        updated = suspend_license(license, actor=request.user, reason=reason)
        return Response(LicenseSerializer(updated).data)

    @action(detail=True, methods=["post"], url_path="revoke", url_name="revoke")
    def revoke(self, request, id: UUID):
        license = self.get_object()
        reason = request.data.get("reason", "")
        updated = revoke_license(license, actor=request.user, reason=reason)
        return Response(LicenseSerializer(updated).data)


# ---------------------------------------------------------------------------
# License Activation ViewSet (admin view – list only)
# ---------------------------------------------------------------------------
class LicenseActivationViewSet(ReadOnlyModelViewSet):
    """
    List and view activations. Admin only.
    """
    permission_classes = [IsAdmin]
    serializer_class = LicenseActivationSerializer
    pagination_class = LicensingPagination

    def get_queryset(self):
        qs = LicenseActivation.objects.select_related("license").order_by("-activated_at")
        license_id = self.request.query_params.get("license_id")
        if license_id:
            qs = qs.filter(license_id=license_id)
        status_filter = self.request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs


# ---------------------------------------------------------------------------
# Client activation endpoints (public)
# ---------------------------------------------------------------------------
class LicenseActivateView(APIView):
    """
    POST /api/licensing/activate/
    Activate a license for an instance.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LicenseActivationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        activation = activate_license(
            license_key=serializer.validated_data["license_key"],
            instance_id=serializer.validated_data["instance_id"],
            hostname=serializer.validated_data.get("hostname", ""),
            software_version=serializer.validated_data.get("software_version", ""),
            ip_address=self._get_client_ip(request),
        )
        return Response(LicenseActivationSerializer(activation).data, status=status.HTTP_200_OK)

    def _get_client_ip(self, request):
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            return x_forwarded_for.split(",")[0]
        return request.META.get("REMOTE_ADDR")


class LicenseDeactivateView(APIView):
    """
    POST /api/licensing/deactivate/
    Deactivate a license instance.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LicenseActivationDeactivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        activation = deactivate_license(serializer.validated_data["instance_id"])
        return Response(
            {"detail": "Deactivated successfully", "instance_id": activation.instance_id},
            status=status.HTTP_200_OK,
        )


class LicenseHeartbeatView(APIView):
    """
    POST /api/licensing/heartbeat/
    Update last_seen_at and report usage.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = LicenseActivationHeartbeatSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        activation = license_heartbeat(
            instance_id=serializer.validated_data["instance_id"],
            current_users=serializer.validated_data.get("current_users"),
            current_peers=serializer.validated_data.get("current_peers"),
            current_clients=serializer.validated_data.get("current_clients"),
            storage_used_gb=serializer.validated_data.get("storage_used_gb"),
        )
        return Response(
            {"detail": "Heartbeat recorded", "last_seen_at": activation.last_seen_at},
            status=status.HTTP_200_OK,
        )


class LicenseValidateView(APIView):
    """
    POST /api/licensing/validate/
    Check if a license is valid (used by API gateway or middleware).
    """
    permission_classes = [AllowAny]

    def post(self, request):
        license_key = request.data.get("license_key")
        if not license_key:
            return Response({"valid": False, "error": "license_key required"}, status=status.HTTP_400_BAD_REQUEST)
        is_valid, license, error = validate_license(license_key)
        if not is_valid:
            return Response({"valid": False, "error": error}, status=status.HTTP_401_UNAUTHORIZED)
        return Response({
            "valid": True,
            "license_key": license.license_key,
            "customer_name": license.customer_name,
            "valid_until": license.valid_until.isoformat() if license.valid_until else None,
            "license_type": license.license_type,
            "max_users": license.max_users,
            "max_peers": license.max_peers,
            "max_clients": license.max_clients,
            "enabled_features": license.enabled_features,
        }, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Offline activation endpoints
# ---------------------------------------------------------------------------
class OfflineActivationRequestView(APIView):
    """
    POST /api/licensing/offline/request/
    Generate an offline activation request (client side).
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = OfflineActivationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = generate_offline_activation_request(
            license_key=serializer.validated_data["license_key"],
            machine_fingerprint=serializer.validated_data["machine_fingerprint"],
        )
        return Response(payload, status=status.HTTP_200_OK)


class OfflineActivationProcessView(APIView):
    """
    POST /api/licensing/offline/process/
    Process offline activation request (admin side).
    """
    permission_classes = [IsAdmin]

    def post(self, request):
        payload = request.data
        result = process_offline_activation(payload, actor=request.user)
        return Response(result, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Dashboard summary (admin)
# ---------------------------------------------------------------------------
class LicenseDashboardView(APIView):
    """
    GET /api/licensing/admin/dashboard/
    """
    permission_classes = [IsAdmin]

    def get(self, request):
        summary = get_license_dashboard_summary()
        serializer = LicenseDashboardSummarySerializer(summary)
        return Response(serializer.data)