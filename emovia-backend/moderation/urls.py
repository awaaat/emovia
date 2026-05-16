"""
moderation/urls.py

URL configuration for the moderation app.

Mounted under /api/moderation/ in the core URL config.
"""

from django.urls import path

from .views import (
    # User endpoints
    ReportListView,
    ReportDetailView,
    MyRestrictionsView,
    AppealRequestView,
    # Admin endpoints
    AdminReportListView,
    AdminFlagListView,
    AdminUserHistoryView,
    AdminWarnView,
    AdminBanView,
    AdminMuteView,
    AdminResolveAppealView,
    AdminBlockContentView,
    AdminSummaryView,
    # Internal endpoints
    InternalFlagCreateView,
)

app_name = "moderation"

urlpatterns = [
    # User endpoints
    path("reports/", ReportListView.as_view(), name="report-list"),
    path("reports/<uuid:pk>/", ReportDetailView.as_view(), name="report-detail"),
    path("my-restrictions/", MyRestrictionsView.as_view(), name="my-restrictions"),
    path("appeals/<uuid:history_id>/", AppealRequestView.as_view(), name="appeal-request"),

    # Admin endpoints
    path("admin/reports/", AdminReportListView.as_view(), name="admin-report-list"),
    path("admin/reports/<uuid:pk>/", AdminReportListView.as_view(), name="admin-report-resolve"),
    path("admin/flags/", AdminFlagListView.as_view(), name="admin-flag-list"),
    path("admin/flags/<uuid:pk>/", AdminFlagListView.as_view(), name="admin-flag-resolve"),
    path("admin/user-history/<uuid:user_id>/", AdminUserHistoryView.as_view(), name="admin-user-history"),
    path("admin/warn/", AdminWarnView.as_view(), name="admin-warn"),
    path("admin/ban/", AdminBanView.as_view(), name="admin-ban"),
    path("admin/mute/", AdminMuteView.as_view(), name="admin-mute"),
    path("admin/appeals/<uuid:history_id>/resolve/", AdminResolveAppealView.as_view(), name="admin-resolve-appeal"),
    path("admin/block-content/", AdminBlockContentView.as_view(), name="admin-block-content"),
    path("admin/summary/", AdminSummaryView.as_view(), name="admin-summary"),

    # Internal (service-to-service)
    path("internal/flag/", InternalFlagCreateView.as_view(), name="internal-flag"),
]