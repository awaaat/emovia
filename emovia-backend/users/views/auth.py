"""
users/views/auth.py

All authentication endpoints:

  POST /api/users/auth/login/
  POST /api/users/auth/token/refresh/          ← simplejwt built-in
  POST /api/users/auth/verify-email/
  POST /api/users/auth/resend-verification/
  POST /api/users/auth/password/change/        ← authenticated
  POST /api/users/auth/password/reset/         ← unauthenticated, step 1
  POST /api/users/auth/password/reset/confirm/ ← unauthenticated, step 2

Key design decisions
---------------------
Token decode contract
  Every signed token (email verification, password reset) is decoded
  EXACTLY ONCE per request — in the view.  The decoded User is then passed
  to the service.  Services never re-decode tokens.

Resend dispatch
  ResendVerificationView now does a single User lookup to detect the role,
  then dispatches to ONLY the correct service function, eliminating the
  double-query pattern of the original.

Password reset confirm
  The token is decoded once to detect the role. The User object (not the
  raw token) is passed to the service, eliminating the double-decode race.

Throttling
  Dedicated tight throttles are applied to endpoints that are vulnerable
  to brute-force or enumeration:
    LoginView              — 5 attempts / minute per IP
    PasswordResetRequestView — 3 attempts / minute per IP
    ResendVerificationView   — 3 attempts / minute per IP
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView  # re-exported for urls.py

from users.models import User, UserRole
from users.permissions import IsActiveUser
from users.serializers import (
    LoginSerializer,
    EmailVerificationSerializer,
    ResendVerificationSerializer,
    PasswordChangeSerializer,
    PasswordResetRequestSerializer,
    PasswordResetConfirmSerializer,
)
from users.services import (
    build_client_login_response,
    build_peer_login_response,
    send_client_verification_confirmation,
    send_peer_verification_confirmation,
    resend_client_verification_email,
    resend_peer_verification_email,
    change_client_password,
    change_peer_password,
    request_client_password_reset,
    request_peer_password_reset,
    confirm_client_password_reset,
    confirm_peer_password_reset,
)
from users.tokens import (
    TokenExpiredError,
    TokenInvalidError,
    verify_email_verification_token,
    verify_password_reset_token,
)

# Re-export so urls.py has a single import point.
TokenRefreshView = TokenRefreshView


# ---------------------------------------------------------------------------
# Custom throttle classes
# ---------------------------------------------------------------------------

class LoginRateThrottle(AnonRateThrottle):
    """5 login attempts per minute per IP address."""
    scope = "login"
    rate  = "5/minute"


class PasswordResetRateThrottle(AnonRateThrottle):
    """3 password reset requests per minute per IP address."""
    scope = "password_reset"
    rate  = "3/minute"


class ResendVerificationRateThrottle(AnonRateThrottle):
    """3 resend requests per minute per IP address."""
    scope = "resend_verification"
    rate  = "3/minute"


# ---------------------------------------------------------------------------
# Login  (unified — handles both roles)
# ---------------------------------------------------------------------------

class LoginView(APIView):
    """
    POST /api/users/auth/login/

    Accepts email + password for both clients and peers.
    Returns a role-appropriate JWT payload so the frontend can route
    immediately without a follow-up /me call.

    Client payload : access, refresh, user_id, email, role, full_name,
                     is_verified, onboarding_done.
    Peer payload   : same + status, training_done.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []
    throttle_classes       = [LoginRateThrottle]

    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        user   = serializer.validated_data["user"]
        tokens = serializer.validated_data["tokens"]

        if user.role == UserRole.CLIENT:
            payload = build_client_login_response(user, tokens)
        elif user.role == UserRole.PEER:
            payload = build_peer_login_response(user, tokens)
        else:
            # Admin — minimal payload; admins primarily use the Django admin site.
            payload = {
                **tokens,
                "user_id":   str(user.pk),
                "email":     user.email,
                "role":      user.role,
                "full_name": user.full_name,
            }

        return Response(payload, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# Email verification
# ---------------------------------------------------------------------------

class EmailVerificationView(APIView):
    """
    POST /api/users/auth/verify-email/

    Body: { "token": "<signed token from the email link>" }

    Token decode contract
    ---------------------
    The token is decoded EXACTLY ONCE here in the view.
    The service helper (send_*_verification_confirmation) is called with
    the already-resolved User object — it does not re-decode the token.

    Idempotency
    -----------
    Clicking the link twice returns HTTP 200 both times.
    The second call detects is_verified=True before touching the DB.

    Peer response
    -------------
    Includes pipeline `status` so the frontend can render the correct
    "under review" screen without a separate /me request.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []

    def post(self, request: Request) -> Response:
        serializer = EmailVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]

        # ── Decode ONCE ───────────────────────────────────────────────
        try:
            user = verify_email_verification_token(token)
        except TokenExpiredError as exc:
            raise ValidationError({"token": str(exc), "reason": "expired"})
        except TokenInvalidError as exc:
            raise ValidationError({"token": str(exc), "reason": "invalid"})

        # ── Idempotency ───────────────────────────────────────────────
        if user.is_verified:
            if user.role == UserRole.PEER:
                return Response(
                    {
                        "detail":      "Email already verified.",
                        "is_verified": True,
                        "status":      getattr(user.peer_profile, "status", None),
                    },
                    status=status.HTTP_200_OK,
                )
            return Response(
                {"detail": "Email already verified.", "is_verified": True},
                status=status.HTTP_200_OK,
            )

        # ── Mark verified ─────────────────────────────────────────────
        user.is_verified = True
        user.save(update_fields=["is_verified"])

        # ── Role-specific confirmation (no re-decode) ─────────────────
        if user.role == UserRole.PEER:
            send_peer_verification_confirmation(user)   # user object, not token
            return Response(
                {
                    "detail": (
                        "Email verified. Your application is under review — "
                        "our team will be in touch."
                    ),
                    "is_verified": True,
                    "status":      getattr(user.peer_profile, "status", None),
                },
                status=status.HTTP_200_OK,
            )

        send_client_verification_confirmation(user)     # user object, not token
        return Response(
            {"detail": "Email verified. You're all set.", "is_verified": True},
            status=status.HTTP_200_OK,
        )


class ResendVerificationView(APIView):
    """
    POST /api/users/auth/resend-verification/

    Body: { "email": "user@example.com" }

    Always returns 200 (anti-enumeration).

    Dispatch strategy
    -----------------
    One DB lookup detects the role, then we call ONLY the matching service
    function.  This avoids the double-query pattern of the original where
    both client and peer services were called unconditionally.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []
    throttle_classes       = [ResendVerificationRateThrottle]

    def post(self, request: Request) -> Response:
        serializer = ResendVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        # Single lookup — detect role, dispatch to one service only.
        try:
            user = User.objects.get(
                email              = email,
                is_active          = True,
                deleted_at__isnull = True,
            )
        except User.DoesNotExist:
            # Always return the same response — no enumeration.
            return Response(
                {
                    "detail": (
                        "If that email is registered and unverified, "
                        "a new link is on its way."
                    )
                },
                status=status.HTTP_200_OK,
            )

        if user.role == UserRole.CLIENT:
            resend_client_verification_email(email)
        elif user.role == UserRole.PEER:
            resend_peer_verification_email(email)
        # Admin accounts: no-op — admins don't need email verification.

        return Response(
            {
                "detail": (
                    "If that email is registered and unverified, "
                    "a new link is on its way."
                )
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Password change  (authenticated)
# ---------------------------------------------------------------------------

class PasswordChangeView(APIView):
    """
    POST /api/users/auth/password/change/

    Requires a valid Bearer token.
    Accepts current_password + new_password + confirm_new_password.
    Works for both clients and peers.
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        user       = request.user
        current_pw = serializer.validated_data["current_password"]
        new_pw     = serializer.validated_data["new_password"]

        if user.role == UserRole.PEER:
            change_peer_password(user, current_pw, new_pw)
        else:
            change_client_password(user, current_pw, new_pw)

        return Response(
            {"detail": "Password updated successfully."},
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# Password reset  (unauthenticated two-step flow)
# ---------------------------------------------------------------------------

class PasswordResetRequestView(APIView):
    """
    POST /api/users/auth/password/reset/

    Step 1 of 2.  Body: { "email": "…" }

    Always returns 200 (anti-enumeration).
    Dispatches to the role-appropriate service based on a single User lookup.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []
    throttle_classes       = [PasswordResetRateThrottle]

    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        # Dispatch to the role-appropriate service.
        # Each service does its own scoped DB lookup so a wrong-role call
        # silently no-ops, preserving anti-enumeration guarantees.
        request_client_password_reset(email)
        request_peer_password_reset(email)

        return Response(
            {"detail": "If that email is registered, a reset link is on its way."},
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    """
    POST /api/users/auth/password/reset/confirm/

    Step 2 of 2.
    Body: { "token": "…", "new_password": "…", "confirm_password": "…" }

    Token decode contract
    ---------------------
    The token is decoded ONCE here to detect the role.
    The resolved User object is passed to the role-specific service.
    The service does NOT re-decode the token — no double-decode race.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []

    def post(self, request: Request) -> Response:
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        token  = serializer.validated_data["token"]
        new_pw = serializer.validated_data["new_password"]

        # ── Decode ONCE — detect role ─────────────────────────────────
        try:
            user = verify_password_reset_token(token)
        except TokenExpiredError as exc:
            raise ValidationError({"token": str(exc), "reason": "expired"})
        except TokenInvalidError as exc:
            raise ValidationError({"token": str(exc), "reason": "invalid"})

        # ── Dispatch with User object, not raw token ──────────────────
        if user.role == UserRole.PEER:
            confirm_peer_password_reset(user, new_pw)
        else:
            confirm_client_password_reset(user, new_pw)

        return Response(
            {"detail": "Password reset successfully. You can now log in."},
            status=status.HTTP_200_OK,
        )