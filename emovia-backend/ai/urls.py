"""
ai/urls.py

All AI triage endpoints.
"""

from django.urls import path

from .views import (
    TriageAnalyzeView,
    TaskStatusView,
    HealthCheckView,
)
from .metrics import export_metrics

# Optional OpenAPI endpoints (if drf-spectacular is installed, we import them)
# But to keep it clean, we import them unconditionally and let Django handle missing.
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

app_name = "ai"

urlpatterns = [
    # Main triage endpoints
    path("api/v1/triage/analyze/", TriageAnalyzeView.as_view(), name="triage-analyze"),
    path("api/v1/triage/status/<str:task_id>/", TaskStatusView.as_view(), name="triage-status"),
    path("api/v1/triage/health/", HealthCheckView.as_view(), name="triage-health"),

    # Prometheus metrics endpoint (scraped by monitoring)
    path("metrics", export_metrics, name="prometheus-metrics"),

    # OpenAPI schema and UI (for API documentation)
    path("api/v1/triage/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/v1/triage/docs/", SpectacularSwaggerView.as_view(url_name="ai:schema"), name="swagger-ui"),
]