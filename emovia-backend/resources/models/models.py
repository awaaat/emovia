"""
resources/models/models.py

Curated educational and crisis content for clients and peers.

Design principles:
    - Content is staff‑authored (not user‑generated).
    - Supports rich text, video, audio, PDF, and interactive exercises.
    - Resources can be targeted to specific audiences (clients, peers, both).
    - Progress tracking per user (started, completed, bookmarked).
    - Crisis resources are high‑priority, with emergency contact info.
    - Analytics: views, helpfulness ratings, completion rates.
"""

from __future__ import annotations

import uuid
from typing import Optional, List, Dict, Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator, URLValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class ResourceType(models.TextChoices):
    ARTICLE = "article", _("Article / blog post")
    VIDEO = "video", _("Video")
    AUDIO = "audio", _("Audio / podcast")
    EXERCISE = "exercise", _("Interactive exercise")
    PDF = "pdf", _("PDF document")
    EXTERNAL_LINK = "external_link", _("External link")


class ResourceTopic(models.TextChoices):
    ANXIETY = "anxiety", _("Anxiety")
    DEPRESSION = "depression", _("Depression")
    STRESS = "stress", _("Stress management")
    GRIEF = "grief", _("Grief and loss")
    RELATIONSHIPS = "relationships", _("Relationships")
    SELF_CARE = "self_care", _("Self‑care")
    MINDFULNESS = "mindfulness", _("Mindfulness")
    SLEEP = "sleep", _("Sleep")
    TRAUMA = "trauma", _("Trauma")
    CRISIS = "crisis", _("Crisis / emergency")
    SKILLS = "skills", _("Coping skills")
    PEER_SUPPORT = "peer_support", _("Peer support")


class Audience(models.TextChoices):
    CLIENT = "client", _("Client only")
    PEER = "peer", _("Peer only")
    BOTH = "both", _("Both clients and peers")
    STAFF = "staff", _("Staff only")


class Difficulty(models.TextChoices):
    BEGINNER = "beginner", _("Beginner")
    INTERMEDIATE = "intermediate", _("Intermediate")
    ADVANCED = "advanced", _("Advanced")


class ProgressStatus(models.TextChoices):
    NOT_STARTED = "not_started", _("Not started")
    IN_PROGRESS = "in_progress", _("In progress")
    COMPLETED = "completed", _("Completed")
    BOOKMARKED = "bookmarked", _("Bookmarked")


# ---------------------------------------------------------------------------
# 1. Resource Category (taxonomy)
# ---------------------------------------------------------------------------

class ResourceCategory(models.Model):
    """
    Hierarchical category for organising resources.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, db_index=True)
    description = models.TextField(blank=True)
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True, related_name="children"
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    icon = models.CharField(max_length=50, blank=True, help_text="CSS icon class or emoji")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("resource category")
        verbose_name_plural = _("resource categories")
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# 2. Resource (core content model)
# ---------------------------------------------------------------------------

class Resource(models.Model):
    """
    A single piece of educational or crisis content.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    # Basic info
    title = models.CharField(max_length=255)
    slug = models.SlugField(unique=True, db_index=True)
    summary = models.TextField(max_length=500, help_text="Short description shown in listings.")
    content = models.TextField(blank=True, help_text="Rich text content (HTML/Markdown).")

    # Type and classification
    resource_type = models.CharField(max_length=20, choices=ResourceType.choices, db_index=True)
    topics = models.JSONField(
        default=list,
        help_text=_("List of topic keys (e.g., ['anxiety', 'stress'])."),
    )
    categories = models.ManyToManyField(ResourceCategory, blank=True, related_name="resources")
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.BOTH)
    difficulty = models.CharField(max_length=12, choices=Difficulty.choices, blank=True)

    # Media
    cover_image_url = models.URLField(blank=True)
    video_url = models.URLField(blank=True)
    audio_url = models.URLField(blank=True)
    external_url = models.URLField(blank=True, help_text="For external_link type")
    pdf_file = models.FileField(upload_to="resources/pdfs/", blank=True)

    # Duration
    estimated_minutes = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Estimated reading/listening time in minutes."
    )

    # Crisis flag (special handling)
    is_crisis_resource = models.BooleanField(default=False, db_index=True,
        help_text="If true, shown prominently in crisis flows.")
    emergency_phone = models.CharField(max_length=20, blank=True, help_text="Crisis hotline number.")
    emergency_instructions = models.TextField(blank=True)

    # Publishing
    published_at = models.DateTimeField(default=timezone.now, db_index=True)
    unpublished_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=True, db_index=True)

    # SEO / metadata
    meta_title = models.CharField(max_length=120, blank=True)
    meta_description = models.CharField(max_length=320, blank=True)

    # Admin ordering
    sort_order = models.PositiveSmallIntegerField(default=0)
    featured = models.BooleanField(default=False, help_text="Show on homepage/dashboard.")

    # Stats (denormalised, updated via signals/tasks)
    view_count = models.PositiveIntegerField(default=0)
    helpful_count = models.PositiveIntegerField(default=0)
    not_helpful_count = models.PositiveIntegerField(default=0)
    completion_count = models.PositiveIntegerField(default=0)

    # Metadata
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="resources_created"
    )
    updated_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name="resources_updated"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        verbose_name = _("resource")
        verbose_name_plural = _("resources")
        ordering = ["-featured", "sort_order", "-published_at"]
        indexes = [
            models.Index(fields=["slug", "is_published"]),
            models.Index(fields=["resource_type", "is_published"]),
            models.Index(fields=["is_crisis_resource", "is_published"]),
            models.Index(fields=["audience", "is_published"]),
        ]

    def __str__(self):
        return self.title

    @property
    def is_available(self) -> bool:
        """Check if resource is currently published and not expired."""
        now = timezone.now()
        return (
            self.is_published
            and (self.published_at <= now)
            and (self.unpublished_at is None or self.unpublished_at > now)
            and self.deleted_at is None
        )

    @property
    def helpful_percentage(self) -> float:
        total = self.helpful_count + self.not_helpful_count
        if total == 0:
            return 0.0
        return round(self.helpful_count / total * 100, 1)

    def soft_delete(self):
        self.deleted_at = timezone.now()
        self.is_published = False
        self.save(update_fields=["deleted_at", "is_published"])


# ---------------------------------------------------------------------------
# 3. User Resource Progress (tracking)
# ---------------------------------------------------------------------------

class UserResourceProgress(models.Model):
    """
    Tracks a user's interaction with a resource.
    One row per (user, resource).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="resource_progress")
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="user_progress")

    status = models.CharField(max_length=15, choices=ProgressStatus.choices, default=ProgressStatus.NOT_STARTED)
    progress_percent = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])

    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    bookmarked_at = models.DateTimeField(null=True, blank=True)

    # For exercises: store answers or state (JSON)
    exercise_data = models.JSONField(default=dict, blank=True)

    # Auditing
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("user resource progress")
        verbose_name_plural = _("user resource progress")
        unique_together = [("user", "resource")]
        indexes = [
            models.Index(fields=["user", "status"]),
            models.Index(fields=["user", "bookmarked_at"]),
            models.Index(fields=["resource", "status"]),
        ]

    def __str__(self):
        return f"{self.user.email} – {self.resource.title} – {self.status}"


# ---------------------------------------------------------------------------
# 4. Resource Feedback (helpfulness rating)
# ---------------------------------------------------------------------------

class ResourceFeedback(models.Model):
    """
    User rating on whether a resource was helpful.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="resource_feedback")
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="feedback")

    helpful = models.BooleanField()
    comment = models.TextField(blank=True, max_length=500)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("resource feedback")
        verbose_name_plural = _("resource feedback")
        unique_together = [("user", "resource")]  # One rating per user per resource
        indexes = [
            models.Index(fields=["resource", "helpful"]),
        ]

    def __str__(self):
        return f"{self.user.email} → {self.resource.title}: helpful={self.helpful}"


# ---------------------------------------------------------------------------
# 5. Resource View Log (analytics, one row per view)
# ---------------------------------------------------------------------------

class ResourceView(models.Model):
    """
    Log of each time a resource is viewed (for analytics).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="views")
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="resource_views")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    viewed_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = _("resource view")
        verbose_name_plural = _("resource views")
        ordering = ["-viewed_at"]
        indexes = [
            models.Index(fields=["resource", "viewed_at"]),
            models.Index(fields=["user", "viewed_at"]),
        ]

    def __str__(self):
        return f"View of {self.resource.title} at {self.viewed_at}"


# ---------------------------------------------------------------------------
# 6. Resource Collection (curated sets, e.g., "Stress Management Week")
# ---------------------------------------------------------------------------

class ResourceCollection(models.Model):
    """
    Curated collection of resources (e.g., "Anxiety Toolkit", "Peer Training").
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True, db_index=True)
    description = models.TextField(blank=True)
    cover_image_url = models.URLField(blank=True)

    resources = models.ManyToManyField(Resource, through="CollectionResource", related_name="collections")
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.BOTH)
    is_published = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("resource collection")
        verbose_name_plural = _("resource collections")
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# 7. Through model for Collection → Resource ordering
# ---------------------------------------------------------------------------

class CollectionResource(models.Model):
    """
    Ordered many‑to‑many relationship between Collection and Resource.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    collection = models.ForeignKey(ResourceCollection, on_delete=models.CASCADE)
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        unique_together = [("collection", "resource")]
        ordering = ["sort_order"]

    def __str__(self):
        return f"{self.collection.name} → {self.resource.title}"


# ---------------------------------------------------------------------------
# 8. Crisis Resource Hotline (geolocated)
# ---------------------------------------------------------------------------

class CrisisHotline(models.Model):
    """
    Country‑specific crisis hotlines, shown based on user's IP or profile.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    country_code = models.CharField(max_length=2, db_index=True)
    region = models.CharField(max_length=100, blank=True, help_text="State/province if applicable.")
    name = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=30)
    sms_number = models.CharField(max_length=30, blank=True, help_text="Text line if different.")
    website = models.URLField(blank=True)
    is_24h = models.BooleanField(default=True)
    hours = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("crisis hotline")
        verbose_name_plural = _("crisis hotlines")
        ordering = ["country_code", "sort_order"]

    def __str__(self):
        return f"{self.country_code} – {self.name}"