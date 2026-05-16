"""
resources/serializers/serializers.py

REST serializers for resource management.

Design principles:
    - Separate serializers for list, detail, create, update.
    - Nested representations for categories, collections.
    - Read‑only fields for view counts, helpful percentages.
    - Validation for publishing dates, URLs, crisis resource fields.
"""

from rest_framework import serializers
from django.utils import timezone
from typing import Dict, Any, Optional

from resources.models import (
    ResourceCategory,
    Resource,
    UserResourceProgress,
    ResourceFeedback,
    ResourceView,
    ResourceCollection,
    CollectionResource,
    CrisisHotline,
    ResourceType,
    ResourceTopic,
    Audience,
    Difficulty,
    ProgressStatus,
)


# ---------------------------------------------------------------------------
# Resource Category serializers
# ---------------------------------------------------------------------------

class ResourceCategorySerializer(serializers.ModelSerializer):
    """Full category detail."""
    parent_name = serializers.CharField(source="parent.name", read_only=True)
    child_count = serializers.SerializerMethodField()

    class Meta:
        model = ResourceCategory
        fields = [
            "id", "name", "slug", "description", "parent", "parent_name",
            "sort_order", "is_active", "icon", "child_count", "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "child_count"]

    def get_child_count(self, obj: ResourceCategory) -> int:
        return obj.children.filter(is_active=True).count()


class ResourceCategoryCreateSerializer(serializers.ModelSerializer):
    """Create a new category."""
    class Meta:
        model = ResourceCategory
        fields = ["name", "slug", "description", "parent", "sort_order", "icon"]


# ---------------------------------------------------------------------------
# Resource serializers
# ---------------------------------------------------------------------------

class ResourceListSerializer(serializers.ModelSerializer):
    """Lightweight resource list view (no content body)."""
    resource_type_display = serializers.CharField(source="get_resource_type_display", read_only=True)
    audience_display = serializers.CharField(source="get_audience_display", read_only=True)
    category_names = serializers.SerializerMethodField()
    helpful_percentage = serializers.FloatField(read_only=True)

    class Meta:
        model = Resource
        fields = [
            "id", "slug", "title", "summary", "resource_type", "resource_type_display",
            "cover_image_url", "estimated_minutes", "audience", "audience_display",
            "is_crisis_resource", "featured", "published_at", "view_count",
            "helpful_count", "helpful_percentage", "category_names",
        ]
        read_only_fields = fields

    def get_category_names(self, obj: Resource) -> list[str]:
        return list(obj.categories.values_list("name", flat=True))


class ResourceDetailSerializer(serializers.ModelSerializer):
    """Full resource detail with content."""
    resource_type_display = serializers.CharField(source="get_resource_type_display", read_only=True)
    audience_display = serializers.CharField(source="get_audience_display", read_only=True)
    difficulty_display = serializers.CharField(source="get_difficulty_display", read_only=True)
    categories = ResourceCategorySerializer(many=True, read_only=True)
    helpful_percentage = serializers.FloatField(read_only=True)
    is_available = serializers.BooleanField(read_only=True)
    user_progress = serializers.SerializerMethodField()
    user_feedback = serializers.SerializerMethodField()

    class Meta:
        model = Resource
        fields = [
            "id", "slug", "title", "summary", "content", "resource_type", "resource_type_display",
            "topics", "categories", "audience", "audience_display", "difficulty", "difficulty_display",
            "cover_image_url", "video_url", "audio_url", "external_url", "pdf_file",
            "estimated_minutes", "is_crisis_resource", "emergency_phone", "emergency_instructions",
            "published_at", "featured", "view_count", "helpful_count", "not_helpful_count",
            "helpful_percentage", "is_available", "user_progress", "user_feedback",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "slug", "view_count", "helpful_count", "not_helpful_count",
            "helpful_percentage", "created_at", "updated_at", "is_available",
        ]

    def get_user_progress(self, obj: Resource) -> Dict[str, Any] | None:
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            progress = UserResourceProgress.objects.filter(
                user=request.user, resource=obj
            ).first()
            if progress:
                return {
                    "status": progress.status,
                    "progress_percent": progress.progress_percent,
                    "started_at": progress.started_at,
                    "completed_at": progress.completed_at,
                    "bookmarked_at": progress.bookmarked_at,
                }
        return None

    def get_user_feedback(self, obj: Resource) -> Dict[str, Any] | None:
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            feedback = ResourceFeedback.objects.filter(
                user=request.user, resource=obj
            ).first()
            if feedback:
                return {"helpful": feedback.helpful, "comment": feedback.comment}
        return None


class ResourceCreateSerializer(serializers.ModelSerializer):
    """Create a new resource (admin only)."""
    class Meta:
        model = Resource
        fields = [
            "title", "slug", "summary", "content", "resource_type", "topics",
            "categories", "audience", "difficulty", "cover_image_url", "video_url",
            "audio_url", "external_url", "pdf_file", "estimated_minutes",
            "is_crisis_resource", "emergency_phone", "emergency_instructions",
            "published_at", "unpublished_at", "featured", "sort_order",
            "meta_title", "meta_description",
        ]

    def validate(self, attrs):
        resource_type = attrs.get("resource_type")
        if resource_type == ResourceType.EXTERNAL_LINK and not attrs.get("external_url"):
            raise serializers.ValidationError({"external_url": "External URL is required for external_link type."})
        if resource_type == ResourceType.VIDEO and not attrs.get("video_url"):
            raise serializers.ValidationError({"video_url": "Video URL is required for video type."})
        if resource_type == ResourceType.AUDIO and not attrs.get("audio_url"):
            raise serializers.ValidationError({"audio_url": "Audio URL is required for audio type."})
        if attrs.get("is_crisis_resource") and not attrs.get("emergency_phone"):
            raise serializers.ValidationError({"emergency_phone": "Emergency phone is required for crisis resources."})
        return attrs


class ResourceUpdateSerializer(serializers.ModelSerializer):
    """Update an existing resource (partial allowed)."""
    class Meta:
        model = Resource
        fields = [
            "title", "slug", "summary", "content", "resource_type", "topics",
            "categories", "audience", "difficulty", "cover_image_url", "video_url",
            "audio_url", "external_url", "pdf_file", "estimated_minutes",
            "is_crisis_resource", "emergency_phone", "emergency_instructions",
            "published_at", "unpublished_at", "is_published", "featured", "sort_order",
            "meta_title", "meta_description",
        ]

    def validate(self, attrs):
        # Same validation as create
        resource_type = attrs.get("resource_type", self.instance.resource_type if self.instance else None)
        if resource_type == ResourceType.EXTERNAL_LINK:
            url = attrs.get("external_url", self.instance.external_url if self.instance else None)
            if not url:
                raise serializers.ValidationError({"external_url": "External URL is required for external_link type."})
        if attrs.get("is_crisis_resource") and not attrs.get("emergency_phone"):
            if not (self.instance and self.instance.emergency_phone):
                raise serializers.ValidationError({"emergency_phone": "Emergency phone is required for crisis resources."})
        return attrs


# ---------------------------------------------------------------------------
# User Resource Progress serializers
# ---------------------------------------------------------------------------

class UserResourceProgressSerializer(serializers.ModelSerializer):
    resource_title = serializers.CharField(source="resource.title", read_only=True)
    resource_slug = serializers.CharField(source="resource.slug", read_only=True)
    resource_cover = serializers.URLField(source="resource.cover_image_url", read_only=True)

    class Meta:
        model = UserResourceProgress
        fields = [
            "id", "resource_id", "resource_title", "resource_slug", "resource_cover",
            "status", "progress_percent", "started_at", "completed_at", "bookmarked_at",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class ProgressUpdateSerializer(serializers.Serializer):
    """Update progress for a resource."""
    status = serializers.ChoiceField(choices=ProgressStatus.choices, required=False)
    progress_percent = serializers.IntegerField(min_value=0, max_value=100, required=False)
    exercise_data = serializers.JSONField(required=False)


class BookmarkToggleSerializer(serializers.Serializer):
    """Toggle bookmark status."""
    bookmarked = serializers.BooleanField()


# ---------------------------------------------------------------------------
# Resource Feedback serializers
# ---------------------------------------------------------------------------

class ResourceFeedbackSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.get_full_name", read_only=True)
    resource_title = serializers.CharField(source="resource.title", read_only=True)

    class Meta:
        model = ResourceFeedback
        fields = ["id", "resource_id", "resource_title", "helpful", "comment", "user_name", "created_at"]
        read_only_fields = ["id", "created_at"]


class ResourceFeedbackCreateSerializer(serializers.Serializer):
    """Submit feedback on a resource."""
    helpful = serializers.BooleanField()
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True)


# ---------------------------------------------------------------------------
# Resource Collection serializers
# ---------------------------------------------------------------------------

class CollectionResourceSerializer(serializers.ModelSerializer):
    resource_title = serializers.CharField(source="resource.title", read_only=True)
    resource_slug = serializers.CharField(source="resource.slug", read_only=True)

    class Meta:
        model = CollectionResource
        fields = ["id", "resource_id", "resource_title", "resource_slug", "sort_order"]


class ResourceCollectionSerializer(serializers.ModelSerializer):
    resources = CollectionResourceSerializer(source="collectionresource_set", many=True, read_only=True)
    resource_count = serializers.SerializerMethodField()
    audience_display = serializers.CharField(source="get_audience_display", read_only=True)

    class Meta:
        model = ResourceCollection
        fields = [
            "id", "name", "slug", "description", "cover_image_url", "audience",
            "audience_display", "is_published", "sort_order", "resources", "resource_count",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "resource_count"]

    def get_resource_count(self, obj: ResourceCollection) -> int:
        return obj.resources.count()


class ResourceCollectionCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ResourceCollection
        fields = ["name", "slug", "description", "cover_image_url", "audience", "sort_order"]


class ResourceCollectionAddResourceSerializer(serializers.Serializer):
    """Add a resource to a collection."""
    resource_id = serializers.UUIDField()
    sort_order = serializers.IntegerField(min_value=0, default=0)


# ---------------------------------------------------------------------------
# Crisis Hotline serializers
# ---------------------------------------------------------------------------

class CrisisHotlineSerializer(serializers.ModelSerializer):
    class Meta:
        model = CrisisHotline
        fields = "__all__"
        read_only_fields = ["id", "created_at", "updated_at"]


class CrisisHotlineListSerializer(serializers.ModelSerializer):
    """Lightweight crisis hotline list (filtered by country)."""
    class Meta:
        model = CrisisHotline
        fields = ["id", "country_code", "region", "name", "phone_number", "sms_number", "is_24h", "website"]


# ---------------------------------------------------------------------------
# Dashboard summary serializers
# ---------------------------------------------------------------------------

class ResourceDashboardSummarySerializer(serializers.Serializer):
    total_resources = serializers.IntegerField()
    published_resources = serializers.IntegerField()
    crisis_resources = serializers.IntegerField()
    total_views = serializers.IntegerField()
    total_completions = serializers.IntegerField()
    avg_helpful_percentage = serializers.FloatField()
    top_resources = ResourceListSerializer(many=True)