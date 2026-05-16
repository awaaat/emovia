"""
users/models/peer.py

PeerProfile - lived-experience supporter.
Peers go through a vetting pipeline before they can accept sessions.
Email verification is REQUIRED for peers before they go active.

Changes vs original
--------------------
  - Added terms_version / privacy_version / code_of_conduct_version for
    re-consent flows (same pattern as ClientProfile).
  - Added needs_reconsent property.
  - Added accepts_vent_sessions for peers willing to handle venting/anger sessions.
  - topic_tags NOTE added as a reminder to migrate to M2M before matching
    logic is built.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from .base import User


class PeerStatus(models.TextChoices):
    APPLIED   = "applied",   _("Applied")
    SCREENING = "screening", _("In screening")
    TRAINING  = "training",  _("In training")
    ACTIVE    = "active",    _("Active")
    SUSPENDED = "suspended", _("Suspended")
    RETIRED   = "retired",   _("Retired")


class AvailabilitySlot(models.TextChoices):
    MORNING   = "morning",   _("Morning (6am-12pm)")
    AFTERNOON = "afternoon", _("Afternoon (12pm-6pm)")
    EVENING   = "evening",   _("Evening (6pm-10pm)")
    LATE      = "late",      _("Late night (10pm-2am)")


class PeerProfile(models.Model):
    """
    1-to-1 extension of User (role=PEER).
    Auto-created by post_save signal on User.
    """

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="peer_profile",
        primary_key=True,
    )

    # Identity / display
    display_name    = models.CharField(_("display name"), max_length=60, blank=True)
    bio             = models.TextField(
        _("bio"), max_length=800, blank=True,
        help_text=_("Visible to clients before booking."),
    )
    avatar          = models.ImageField(
        _("avatar"), upload_to="avatars/peers/%Y/%m/",
        null=True, blank=True,
    )

    # Lived-experience topics (pipe-separated)
    # TODO: migrate to ManyToManyField(Tag) before building matching queries.
    experience_tags = models.CharField(
        _("experience tags"), max_length=500, blank=True,
        help_text=_("Topics the peer has lived experience with (pipe-separated)."),
    )

    # Vetting pipeline
    status            = models.CharField(
        _("status"),
        max_length=20,
        choices=PeerStatus.choices,
        default=PeerStatus.APPLIED,
        db_index=True,
    )
    status_changed_at = models.DateTimeField(null=True, blank=True)
    vetting_notes     = models.TextField(blank=True)  # internal staff-only field

    # Training
    training_modules_completed = models.PositiveSmallIntegerField(default=0)
    training_completed_at      = models.DateTimeField(null=True, blank=True)

    # Availability
    timezone             = models.CharField(_("timezone"), max_length=64, blank=True)
    language             = models.CharField(_("language"), max_length=10, default="en")
    availability_slots   = models.CharField(
        _("availability slots"), max_length=200, blank=True,
    )
    max_sessions_per_week = models.PositiveSmallIntegerField(
        _("max sessions/week"), default=5,
    )
    is_available_now = models.BooleanField(
        _("available now"), default=False, db_index=True,
    )
    accepts_vent_sessions = models.BooleanField(
        _("accepts vent sessions"),
        default=False,
        help_text=_(
            "Peer is willing to handle venting/anger/frustration sessions. "
            "Clients may express themselves freely including yelling or strong language."
        ),
    )

    # Session stats (denormalised)
    total_sessions      = models.PositiveIntegerField(default=0)
    sessions_this_month = models.PositiveIntegerField(default=0)
    last_session_at     = models.DateTimeField(null=True, blank=True)
    average_rating      = models.DecimalField(
        _("average rating"), max_digits=3, decimal_places=2, default=0.00,
    )
    total_ratings = models.PositiveIntegerField(default=0)

    # Onboarding
    onboarding_complete = models.BooleanField(default=False)
    onboarding_step     = models.PositiveSmallIntegerField(default=0)

    # Consent timestamps + versioning
    code_of_conduct_accepted_at = models.DateTimeField(null=True, blank=True)
    terms_accepted_at           = models.DateTimeField(null=True, blank=True)
    privacy_accepted_at         = models.DateTimeField(null=True, blank=True)
    terms_version               = models.CharField(
        _("accepted terms version"), max_length=20, blank=True,
    )
    privacy_version = models.CharField(
        _("accepted privacy version"), max_length=20, blank=True,
    )
    code_of_conduct_version = models.CharField(
        _("accepted code of conduct version"), max_length=20, blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("peer profile")
        verbose_name_plural = _("peer profiles")
        indexes = [
            models.Index(fields=["status", "is_available_now"]),
            models.Index(fields=["status", "accepts_vent_sessions"]),
        ]

    def __str__(self) -> str:
        return f"Peer: {self.display_name or self.user.email} [{self.status}]"

    @property
    def is_active_peer(self) -> bool:
        return self.status == PeerStatus.ACTIVE and self.user.is_verified

    def get_experience_tags(self) -> list[str]:
        return [t.strip() for t in self.experience_tags.split("|") if t.strip()]

    def get_availability_slots(self) -> list[str]:
        return [s.strip() for s in self.availability_slots.split("|") if s.strip()]

    @property
    def needs_reconsent(self) -> bool:
        """
        True if the peer has not accepted the current version of any
        consent document.  The platform should gate active sessions behind
        a re-consent flow when this returns True.
        """
        current_terms   = getattr(settings, "CURRENT_TERMS_VERSION",             "")
        current_privacy = getattr(settings, "CURRENT_PRIVACY_VERSION",           "")
        current_coc     = getattr(settings, "CURRENT_CODE_OF_CONDUCT_VERSION",   "")
        if current_terms and self.terms_version != current_terms:
            return True
        if current_privacy and self.privacy_version != current_privacy:
            return True
        if current_coc and self.code_of_conduct_version != current_coc:
            return True
        return False