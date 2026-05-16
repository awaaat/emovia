"""
users/models/client.py

ClientProfile - person seeking emotional support.
No clinically sensitive data here; session notes live in the
sessions app under strict access control.

Changes vs original
--------------------
  - Added terms_version / privacy_version to track which version of the
    ToS and Privacy Policy the client accepted.  When these are bumped in
    settings (CURRENT_TERMS_VERSION, CURRENT_PRIVACY_VERSION) the frontend
    can gate access behind a re-consent modal.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import User


class AnonymityLevel(models.TextChoices):
    FULL       = "full",       _("Fully anonymous")
    FIRST_NAME = "first_name", _("First name only")
    FULL_NAME  = "full_name",  _("Full name visible")


class ClientProfile(models.Model):
    """
    1-to-1 extension of User (role=CLIENT).
    Auto-created by post_save signal on User.
    """

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="client_profile",
        primary_key=True,
    )

    # Display / privacy
    display_name = models.CharField(
        _("display name"), max_length=60, blank=True,
        help_text=_("Shown to peers during sessions. Defaults to 'Anonymous'."),
    )
    anonymity = models.CharField(
        _("anonymity level"),
        max_length=20,
        choices=AnonymityLevel.choices,
        default=AnonymityLevel.FULL,
    )
    avatar = models.ImageField(
        _("avatar"), upload_to="avatars/clients/%Y/%m/",
        null=True, blank=True,
    )

    # Matching context
    timezone = models.CharField(_("timezone"), max_length=64, blank=True)
    language = models.CharField(_("preferred language"), max_length=10, default="en")
    topic_tags = models.CharField(
        _("topic tags"), max_length=500, blank=True,
        help_text=_(
            "Pipe-separated emotional topics selected at onboarding. "
            "TODO: migrate to ManyToManyField(Tag) for queryability."
        ),
    )

    # Session aggregates (denormalised for speed; updated by signals)
    total_sessions      = models.PositiveIntegerField(default=0)
    sessions_this_month = models.PositiveIntegerField(default=0)
    last_session_at     = models.DateTimeField(null=True, blank=True)

    # Onboarding flow
    onboarding_complete = models.BooleanField(default=False)
    onboarding_step     = models.PositiveSmallIntegerField(default=0)

    # Consent timestamps + versioning
    terms_accepted_at   = models.DateTimeField(null=True, blank=True)
    privacy_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_version       = models.CharField(
        _("accepted terms version"), max_length=20, blank=True,
        help_text=_("The ToS version the user accepted (e.g. '2024-01')."),
    )
    privacy_version = models.CharField(
        _("accepted privacy version"), max_length=20, blank=True,
        help_text=_("The Privacy Policy version the user accepted."),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("client profile")
        verbose_name_plural = _("client profiles")

    def __str__(self) -> str:
        return f"Client: {self.display_name or self.user.email}"

    def get_display_name(self) -> str:
        return self.display_name or "Anonymous"

    def get_topic_tags(self) -> list[str]:
        return [t.strip() for t in self.topic_tags.split("|") if t.strip()]

    @property
    def needs_reconsent(self) -> bool:
        """
        True if the user has not yet accepted the current version of the
        Terms of Service or Privacy Policy.

        The frontend should gate access behind a re-consent modal when this
        returns True.  Define CURRENT_TERMS_VERSION and
        CURRENT_PRIVACY_VERSION in settings.py.
        """
        current_terms   = getattr(settings, "CURRENT_TERMS_VERSION",   "")
        current_privacy = getattr(settings, "CURRENT_PRIVACY_VERSION", "")
        if current_terms and self.terms_version != current_terms:
            return True
        if current_privacy and self.privacy_version != current_privacy:
            return True
        return False