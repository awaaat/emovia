"""
users/services/__init__.py

Single import surface for all service layer symbols.
Views import from here — never from sub-modules directly.

Naming conventions
------------------
  ClientRegistrationService  — class, used by ClientRegistrationView
  PeerApplicationService     — class, used by PeerApplicationView
                               (aliases PeerRegistrationService for view clarity)
  build_*_login_response     — functions, used by LoginView
  verify_*_email             — functions, used by EmailVerificationView
  resend_*_verification_*    — functions, used by ResendVerificationView
  change_*_password          — functions, used by PasswordChangeView
  request_*_password_reset   — functions, used by PasswordResetRequestView
  confirm_*_password_reset   — functions, used by PasswordResetConfirmView
  send_*_verification_confirmation — called AFTER token decode in the view
"""
from users.services.client_registration import ClientRegistrationService
from users.services.peer_registration import (
    PeerRegistrationService,
    PeerRegistrationService as PeerApplicationService,   # alias for view clarity
)
from users.services.client_authentication import (
    build_client_login_response,
    verify_client_email,
    send_client_verification_confirmation,
    resend_client_verification_email,
    change_client_password,
    request_client_password_reset,
    confirm_client_password_reset,
)
from users.services.peer_authentication import (
    build_peer_login_response,
    verify_peer_email,
    send_peer_verification_confirmation,
    resend_peer_verification_email,
    change_peer_password,
    request_peer_password_reset,
    confirm_peer_password_reset,
)

__all__ = [
    # Registration classes
    "ClientRegistrationService",
    "PeerRegistrationService",
    "PeerApplicationService",
    # Client auth
    "build_client_login_response",
    "verify_client_email",
    "send_client_verification_confirmation",
    "resend_client_verification_email",
    "change_client_password",
    "request_client_password_reset",
    "confirm_client_password_reset",
    # Peer auth
    "build_peer_login_response",
    "verify_peer_email",
    "send_peer_verification_confirmation",
    "resend_peer_verification_email",
    "change_peer_password",
    "request_peer_password_reset",
    "confirm_peer_password_reset",
]