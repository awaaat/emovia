"""
users/models/base.py

Custom AbstractBaseUser with email-primary authentication.
Two roles (CLIENT / PEER) on the same table; profile detail
in separate 1-to-1 tables. ADMIN role reserved for staff only.

Changes vs original
--------------------
  - soft_delete() now blacklists all outstanding SimpleJWT refresh tokens
    for the user, so a deleted account cannot authenticate for the
    remaining lifetime of its access token (max 30 min) after the next
    token refresh attempt.  Access tokens are still valid until they
    naturally expire — shorten ACCESS_TOKEN_LIFETIME if stricter
    revocation is needed.
  - terms_version / privacy_version fields added to ClientProfile and
    PeerProfile (see those files) to support re-consent flows.
"""
from __future__ import annotations

import uuid

from django.contrib.auth.models import (
    AbstractBaseUser,
    BaseUserManager,
    PermissionsMixin,
)
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# Role enum
# ---------------------------------------------------------------------------

class UserRole(models.TextChoices):
    CLIENT = "client", _("Client")
    PEER   = "peer",   _("Peer")
    ADMIN  = "admin",  _("Admin")


# ---------------------------------------------------------------------------
# Manager
# ---------------------------------------------------------------------------

class UserManager(BaseUserManager):
    """email is the unique identifier, not username."""

    def _create_user(
        self,
        email: str,
        password: str | None,
        **extra_fields,
    ) -> "User":
        if not email:
            raise ValueError(_("An email address is required."))
        email = self.normalize_email(email).lower()
        user  = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(
        self,
        email: str,
        password: str | None = None,
        **extra_fields,
    ) -> "User":
        extra_fields.setdefault("is_staff",     False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("is_active",    True)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str, **extra_fields) -> "User":
        extra_fields.setdefault("is_staff",     True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("role",         UserRole.ADMIN)
        if not extra_fields["is_staff"]:
            raise ValueError(_("Superuser must have is_staff=True."))
        if not extra_fields["is_superuser"]:
            raise ValueError(_("Superuser must have is_superuser=True."))
        return self._create_user(email, password, **extra_fields)

    # Convenience querysets
    def active(self):
        return self.filter(is_active=True, deleted_at__isnull=True)

    def clients(self):
        return self.active().filter(role=UserRole.CLIENT)

    def peers(self):
        return self.active().filter(role=UserRole.PEER)

    def verified_peers(self):
        return self.peers().filter(is_verified=True)


# ---------------------------------------------------------------------------
# Core user model
# ---------------------------------------------------------------------------

class User(AbstractBaseUser, PermissionsMixin):
    """
    Single user table. Role-specific fields live in ClientProfile /
    PeerProfile (1-to-1). This keeps auth queries fast and joins explicit.
    """

    id    = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(_("email address"), unique=True, db_index=True)
    role  = models.CharField(
        _("role"),
        max_length=10,
        choices=UserRole.choices,
        default=UserRole.CLIENT,
        db_index=True,
    )

    first_name = models.CharField(_("first name"), max_length=80, blank=True)
    last_name  = models.CharField(_("last name"),  max_length=80, blank=True)

    is_active   = models.BooleanField(_("active"),         default=True)
    is_staff    = models.BooleanField(_("staff"),          default=False)
    is_verified = models.BooleanField(
        _("email verified"),
        default=False,
        help_text=_(
            "Peers: required before they can accept sessions. "
            "Clients: optional — can verify post-login."
        ),
    )

    # OAuth accounts may have no usable password
    is_social_account = models.BooleanField(
        _("social account"), default=False,
    )
    social_provider = models.CharField(
        _("social provider"), max_length=30, blank=True,
        help_text=_("google | linkedin | facebook | apple"),
    )

    date_joined = models.DateTimeField(_("date joined"), default=timezone.now)
    last_login  = models.DateTimeField(_("last login"),  null=True, blank=True)

    # Soft-delete: anonymise without destroying audit trail
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = UserManager()

    USERNAME_FIELD  = "email"
    REQUIRED_FIELDS = []

    class Meta:
        verbose_name        = _("user")
        verbose_name_plural = _("users")
        ordering            = ["-date_joined"]
        indexes = [
            models.Index(fields=["email", "role"]),
            models.Index(fields=["is_active", "deleted_at"]),
            models.Index(fields=["role", "is_verified"]),
        ]

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    def __str__(self) -> str:
        return f"{self.email} ({self.get_role_display()})"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.email

    @property
    def is_client(self) -> bool:
        return self.role == UserRole.CLIENT

    @property
    def is_peer(self) -> bool:
        return self.role == UserRole.PEER

    @property
    def is_admin_user(self) -> bool:
        return self.role == UserRole.ADMIN or self.is_staff

    @property
    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    # ------------------------------------------------------------------
    # Methods
    # ------------------------------------------------------------------

    def get_profile(self):
        """Return the role-specific profile or None."""
        if self.is_client:
            return getattr(self, "client_profile", None)
        if self.is_peer:
            return getattr(self, "peer_profile", None)
        return None

    def soft_delete(self) -> None:
        """
        Anonymise + deactivate. Preserves FK integrity and audit trail.

        Also blacklists all outstanding SimpleJWT refresh tokens so the
        account cannot be used even if a valid refresh token was cached
        on the client device before deletion.

        Note: access tokens already issued remain valid until they expire
        (max 30 minutes).  If immediate revocation is required, shorten
        ACCESS_TOKEN_LIFETIME in settings.py.
        """
        self.deleted_at = timezone.now()
        self.is_active  = False
        self.email      = f"deleted_{self.pk}@emovia.invalid"
        self.first_name = ""
        self.last_name  = ""
        self.save(update_fields=[
            "deleted_at", "is_active", "email", "first_name", "last_name",
        ])

        # Blacklist all refresh tokens for this user.
        try:
            from rest_framework_simplejwt.token_blacklist.models import (
                OutstandingToken,
                BlacklistedToken,
            )
            for token in OutstandingToken.objects.filter(user=self):
                BlacklistedToken.objects.get_or_create(token=token)
        except Exception:
            # Don't let token blacklisting failures block soft-delete.
            import logging
            logging.getLogger(__name__).exception(
                "Failed to blacklist tokens for user %s during soft_delete.", self.pk
            )