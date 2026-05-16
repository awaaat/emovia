"""
users/urls.py

All URL patterns for the users app.

Registration
  POST  /api/users/register/client/
  POST  /api/users/register/peer/

Authentication
  POST  /api/users/auth/login/
  POST  /api/users/auth/token/refresh/
  POST  /api/users/auth/verify-email/
  POST  /api/users/auth/resend-verification/

Password
  POST  /api/users/auth/password/change/
  POST  /api/users/auth/password/reset/
  POST  /api/users/auth/password/reset/confirm/

Profiles (authenticated)
  GET   /api/users/me/client/
  PATCH /api/users/me/client/
  GET   /api/users/me/peer/
  PATCH /api/users/me/peer/
  PATCH /api/users/me/peer/availability/

Matching (client-facing)
  GET   /api/users/peers/
"""
from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from users.views.registration import ClientRegistrationView, PeerApplicationView
from users.views.auth import (
    LoginView,
    EmailVerificationView,
    ResendVerificationView,
    PasswordChangeView,
    PasswordResetRequestView,
    PasswordResetConfirmView,
)
from users.views.profile import (
    ClientProfileView,
    PeerProfileView,
    PeerAvailabilityView,
    PeerPublicListView,
)

app_name = "users"

urlpatterns = [
    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    path("register/client/", ClientRegistrationView.as_view(), name="register-client"),
    path("register/peer/",   PeerApplicationView.as_view(),   name="register-peer"),

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    path("auth/login/",              LoginView.as_view(),              name="login"),
    path("auth/token/refresh/",      TokenRefreshView.as_view(),       name="token-refresh"),
    path("auth/verify-email/",       EmailVerificationView.as_view(),  name="verify-email"),
    path("auth/resend-verification/", ResendVerificationView.as_view(), name="resend-verification"),

    # ------------------------------------------------------------------
    # Password
    # ------------------------------------------------------------------
    path("auth/password/change/",          PasswordChangeView.as_view(),       name="password-change"),
    path("auth/password/reset/",           PasswordResetRequestView.as_view(), name="password-reset-request"),
    path("auth/password/reset/confirm/",   PasswordResetConfirmView.as_view(), name="password-reset-confirm"),

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------
    path("me/client/",              ClientProfileView.as_view(),    name="client-profile"),
    path("me/peer/",                PeerProfileView.as_view(),      name="peer-profile"),
    path("me/peer/availability/",   PeerAvailabilityView.as_view(), name="peer-availability"),

    # ------------------------------------------------------------------
    # Matching
    # ------------------------------------------------------------------
    path("peers/", PeerPublicListView.as_view(), name="peer-list"),
]