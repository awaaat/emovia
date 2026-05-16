"""
matching/models.py

Handles peer-client matching lifecycle only.
Messages, resources → rooms app.
Availability slots → users app.
"""
from __future__ import annotations

import uuid

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from users.models import ClientProfile, PeerProfile


class MatchStatus(models.TextChoices):
    MATCHING   = "matching",   _("Finding match")
    MATCHED    = "matched",    _("Match found — awaiting peer acceptance")
    ACCEPTED   = "accepted",   _("Accepted — connecting")
    ACTIVE     = "active",     _("Session active")
    COMPLETED  = "completed",  _("Completed")
    CANCELLED  = "cancelled",  _("Cancelled")
    EXPIRED    = "expired",    _("Expired — peer did not respond")
    REPORTED   = "reported",   _("Reported — under review")


class MatchType(models.TextChoices):
    STANDARD  = "standard",  _("Standard support")
    VENT      = "vent",      _("Vent session")
    CRISIS    = "crisis",    _("Crisis support")


class MatchSession(models.Model):
    """
    Core matching record. One per client-peer conversation lifecycle.
    room_id is handed off to the rooms app to create the actual chat room.
    """

    id     = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        ClientProfile, on_delete=models.CASCADE,
        related_name="match_sessions",
    )
    peer = models.ForeignKey(
        PeerProfile, on_delete=models.SET_NULL,
        null=True, blank=True,
        related_name="match_sessions",
    )

    match_type = models.CharField(
        max_length=20, choices=MatchType.choices, default=MatchType.STANDARD,
    )
    topic = models.CharField(max_length=100, db_index=True)
    status = models.CharField(
        max_length=20, choices=MatchStatus.choices,
        default=MatchStatus.MATCHING, db_index=True,
    )

    # Confidence score from the matching algorithm (0.0–1.0)
    match_confidence = models.FloatField(default=0.0)

    # Timing
    expires_at   = models.DateTimeField()
    accepted_at  = models.DateTimeField(null=True, blank=True)
    started_at   = models.DateTimeField(null=True, blank=True)
    ended_at     = models.DateTimeField(null=True, blank=True)

    # Room hand-off — rooms app creates the room using this UUID
    room_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

    # Client feedback
    client_rating   = models.DecimalField(
        max_digits=2, decimal_places=1,
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    client_feedback  = models.TextField(blank=True)
    client_reported  = models.BooleanField(default=False)

    # Peer feedback
    peer_rating     = models.DecimalField(
        max_digits=2, decimal_places=1,
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    peer_feedback    = models.TextField(blank=True)
    peer_reported    = models.BooleanField(default=False)

    # Analytics (written by rooms app on session end)
    session_duration_seconds = models.PositiveIntegerField(default=0)
    message_count            = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = _("match session")
        verbose_name_plural = _("match sessions")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["client", "status", "created_at"]),
            models.Index(fields=["peer",   "status", "created_at"]),
            models.Index(fields=["status", "expires_at"]),
            models.Index(fields=["room_id"]),
        ]

    def __str__(self) -> str:
        peer_label = self.peer.display_name if self.peer else "unmatched"
        return f"{self.client.user.email} ↔ {peer_label} [{self.status}]"

    # ------------------------------------------------------------------
    # State transitions (all perform a targeted save)
    # ------------------------------------------------------------------

    def accept(self, peer: PeerProfile) -> None:
        self.peer        = peer
        self.status      = MatchStatus.ACCEPTED
        self.accepted_at = timezone.now()
        self.save(update_fields=["peer", "status", "accepted_at", "updated_at"])

    def start(self) -> None:
        self.status     = MatchStatus.ACTIVE
        self.started_at = timezone.now()
        self.save(update_fields=["status", "started_at", "updated_at"])

    def complete(self) -> None:
        self.status   = MatchStatus.COMPLETED
        self.ended_at = timezone.now()
        if self.started_at:
            self.session_duration_seconds = int(
                (self.ended_at - self.started_at).total_seconds()
            )
        self.save(update_fields=[
            "status", "ended_at", "session_duration_seconds", "updated_at",
        ])

    def cancel(self) -> None:
        self.status   = MatchStatus.CANCELLED
        self.ended_at = timezone.now()
        self.save(update_fields=["status", "ended_at", "updated_at"])

    def expire(self) -> None:
        self.status   = MatchStatus.EXPIRED
        self.ended_at = timezone.now()
        self.save(update_fields=["status", "ended_at", "updated_at"])

    @property
    def is_expired(self) -> bool:
        return (
            self.expires_at < timezone.now()
            and self.status not in (
                MatchStatus.COMPLETED,
                MatchStatus.CANCELLED,
                MatchStatus.EXPIRED,
            )
        )

    @property
    def duration_minutes(self) -> int:
        return self.session_duration_seconds // 60


class MatchQueue(models.Model):
    """
    Clients who requested a match but no peer was available.
    A background task polls this to retry matching.
    """

    class Priority(models.IntegerChoices):
        NORMAL    = 1, _("Normal")
        HIGH      = 2, _("High")
        EMERGENCY = 3, _("Emergency")

    client     = models.OneToOneField(
        ClientProfile, on_delete=models.CASCADE, related_name="match_queue_entry",
    )
    topic      = models.CharField(max_length=100)
    priority   = models.IntegerField(choices=Priority.choices, default=Priority.NORMAL)
    entered_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_active  = models.BooleanField(default=True, db_index=True)

    class Meta:
        verbose_name        = _("match queue entry")
        verbose_name_plural = _("match queue entries")
        ordering            = ["-priority", "entered_at"]
        indexes = [
            models.Index(fields=["is_active", "priority", "entered_at"]),
        ]

    def __str__(self) -> str:
        return f"Queue: {self.client.user.email} – {self.topic} (priority {self.priority})"


class MatchAttempt(models.Model):
    """
    Audit trail of every matching attempt — used for analytics and debugging.
    One MatchSession may have multiple MatchAttempts if the first peer declines.
    """

    class AttemptStatus(models.TextChoices):
        PENDING   = "pending",   _("Pending")
        MATCHED   = "matched",   _("Matched")
        DECLINED  = "declined",  _("Peer declined")
        EXPIRED   = "expired",   _("Expired")
        NO_PEERS  = "no_peers",  _("No peers available")

    session          = models.ForeignKey(
        MatchSession, on_delete=models.CASCADE, related_name="attempts",
    )
    peer             = models.ForeignKey(
        PeerProfile, on_delete=models.SET_NULL, null=True, blank=True,
    )
    status           = models.CharField(
        max_length=20, choices=AttemptStatus.choices, default=AttemptStatus.PENDING,
    )
    confidence_score = models.FloatField(default=0.0)
    response_time_ms = models.PositiveIntegerField(null=True, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)
    resolved_at      = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name        = _("match attempt")
        verbose_name_plural = _("match attempts")
        ordering            = ["-created_at"]
        indexes = [
            models.Index(fields=["session", "status"]),
        ]

    def __str__(self) -> str:
        peer_label = self.peer.display_name if self.peer else "none"
        return f"Attempt #{self.pk}: session {self.session_id} → {peer_label} [{self.status}]"