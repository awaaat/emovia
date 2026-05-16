
"""
users/services/client_registration.py

Registration service for CLIENT accounts only.

Responsibilities:
  - Trigger user + profile creation via the serializer
  - Send verification email (not enforced for clients, but sent)
  - Send welcome email
  - Return structured response payload for the view

Nothing peer-related lives here.
"""
from __future__ import annotations

import logging

from django.conf import settings

from users.models import User
from users.tokens import make_email_verification_token
from users.services._email import send_email

logger = logging.getLogger(__name__)


class ClientRegistrationService:

    @classmethod
    def register(cls, serializer) -> dict:
        user: User = serializer.save()
        cls._send_verification_email(user)
        cls._send_welcome_email(user)

        return {
            "user_id":    str(user.pk),
            "email":      user.email,
            "role":       user.role,
            "is_verified": user.is_verified,
            "message": (
                "Account created. A verification link has been sent to your email — "
                "you can start using Emovia right away."
            ),
        }

    @staticmethod
    def _send_verification_email(user: User) -> None:
        token = make_email_verification_token(user)
        link  = f"{settings.FRONTEND_BASE_URL}/verify-email?token={token}"
        send_email(
            subject  = "Verify your Emovia email address",
            template = "users/emails/verify_email.html",
            context  = {"user": user, "verification_link": link},
            to       = user.email,
        )

    @staticmethod
    def _send_welcome_email(user: User) -> None:
        send_email(
            subject  = "Welcome to Emovia",
            template = "users/emails/welcome_client.html",
            context  = {"user": user},
            to       = user.email,
        )
#### Thank you
