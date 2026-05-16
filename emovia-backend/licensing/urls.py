"""
licensing/urls.py
"""

from django.urls import path

from .views import (
    ProductViewSet,
    LicenseViewSet,
    LicenseActivationViewSet,
    LicenseActivateView,
    LicenseDeactivateView,
    LicenseHeartbeatView,
    LicenseValidateView,
    OfflineActivationRequestView,
    OfflineActivationProcessView,
    LicenseDashboardView,
)

app_name = "licensing"

# Convert ViewSet actions to explicit paths
urlpatterns = [
    # Admin: Products
    path("admin/products/", ProductViewSet.as_view({"get": "list", "post": "create"}), name="product-list"),
    path("admin/products/<uuid:id>/", ProductViewSet.as_view({"get": "retrieve", "put": "update", "patch": "partial_update", "delete": "destroy"}), name="product-detail"),

    # Admin: Licenses
    path("admin/licenses/", LicenseViewSet.as_view({"get": "list", "post": "create"}), name="license-list"),
    path("admin/licenses/<uuid:id>/", LicenseViewSet.as_view({"get": "retrieve", "patch": "partial_update", "delete": "destroy"}), name="license-detail"),
    path("admin/licenses/<uuid:id>/renew/", LicenseViewSet.as_view({"post": "renew"}), name="license-renew"),
    path("admin/licenses/<uuid:id>/suspend/", LicenseViewSet.as_view({"post": "suspend"}), name="license-suspend"),
    path("admin/licenses/<uuid:id>/revoke/", LicenseViewSet.as_view({"post": "revoke"}), name="license-revoke"),

    # Admin: Activations (read-only)
    path("admin/activations/", LicenseActivationViewSet.as_view({"get": "list"}), name="activation-list"),
    path("admin/activations/<uuid:id>/", LicenseActivationViewSet.as_view({"get": "retrieve"}), name="activation-detail"),

    # Admin: Dashboard
    path("admin/dashboard/", LicenseDashboardView.as_view(), name="dashboard"),

    # Public: Activation endpoints
    path("activate/", LicenseActivateView.as_view(), name="activate"),
    path("deactivate/", LicenseDeactivateView.as_view(), name="deactivate"),
    path("heartbeat/", LicenseHeartbeatView.as_view(), name="heartbeat"),
    path("validate/", LicenseValidateView.as_view(), name="validate"),

    # Offline activation
    path("offline/request/", OfflineActivationRequestView.as_view(), name="offline-request"),
    path("offline/process/", OfflineActivationProcessView.as_view(), name="offline-process"),
]