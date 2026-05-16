"""
organization/urls.py

URL configuration for the organization app.

Mounted under /api/organizations/ in the core URL config.
"""

from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import OrganizationViewSet, AcceptInvitationView

app_name = "organization"

router = DefaultRouter()
router.register("", OrganizationViewSet, basename="organization")

urlpatterns = [
    path("", include(router.urls)),
    path("invitations/accept/", AcceptInvitationView.as_view(), name="accept-invitation"),
]