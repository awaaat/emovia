"""
users/views/registration.py

Two completely separate registration endpoints:
  POST /api/users/register/client/  — ClientRegistrationView
  POST /api/users/register/peer/    — PeerApplicationView

They share no logic by design. Client flow is frictionless;
peer flow is a job application with full scrutiny.

Note: PeerApplicationService is an alias for PeerRegistrationService
defined in users/services/__init__.py for view-layer naming clarity.
"""
from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.serializers.client_registration import ClientRegistrationSerializer
from users.serializers.peer_registration import PeerApplicationSerializer
from users.services import ClientRegistrationService, PeerApplicationService


class ClientRegistrationView(APIView):
    """
    POST /api/users/register/client/

    Register a new client account.

    Minimum friction by design. Only email, password, and consent required.
    Everything else is collected during onboarding after first login.

    Clients can use the platform immediately after registration — email
    verification is encouraged but not enforced.
    """
    permission_classes     = [AllowAny]
    authentication_classes = []

    def post(self, request: Request) -> Response:
        serializer = ClientRegistrationSerializer(
            data    = request.data,
            context = {"request": request},
        )
        serializer.is_valid(raise_exception=True)
        payload = ClientRegistrationService.register(serializer)
        return Response(payload, status=status.HTTP_201_CREATED)


class PeerApplicationView(APIView):
    """
    POST /api/users/register/peer/

    Submit a peer supporter application.

    This is NOT a sign-up form. It is a job application.
    Peers are recruited through the careers section. They must
    provide full identity, lived-experience background, availability,
    and three consent agreements.

    After submission:
      - Account created with status=APPLIED
      - Verification email sent (REQUIRED before vetting progresses)
      - Staff notified to begin screening

    Peers cannot accept sessions until:
      1. Email verified
      2. Vetting passed
      3. Training completed
      4. Status set to ACTIVE by staff
    """
    permission_classes     = [AllowAny]
    authentication_classes = []

    def post(self, request: Request) -> Response:
        serializer = PeerApplicationSerializer(
            data    = request.data,
            context = {"request": request},
        )
        serializer.is_valid(raise_exception=True)
        payload = PeerApplicationService.register(serializer)
        return Response(payload, status=status.HTTP_201_CREATED)