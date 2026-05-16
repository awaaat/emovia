"""
resources/services/resource_service.py

Core service layer for resource management.

Features:
    - Resource CRUD with publishing validation
    - User progress tracking (start, complete, bookmark, update progress)
    - Feedback collection and denormalised count updates
    - View logging and analytics
    - Collection management
    - Crisis hotline lookup by country
    - Dashboard summary generation
"""

from __future__ import annotations

import logging
from typing import Optional, Dict, Any, List, Tuple
from uuid import UUID
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q, Avg, F, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError, PermissionDenied, NotFound

from resources.models import (
    ResourceCategory,
    Resource,
    UserResourceProgress,
    ResourceFeedback,
    ResourceView,
    ResourceCollection,
    CollectionResource,
    CrisisHotline,
    ProgressStatus,
    ResourceType,
    Audience,
)

from users.models import User

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Resource CRUD
# ---------------------------------------------------------------------------
@transaction.atomic
def create_resource(author: User, data: Dict[str, Any]) -> Resource:
    """Create a new resource. Author must be staff/admin."""
    # Ensure categories exist (if provided as IDs)
    category_ids = data.pop("categories", [])
    resource = Resource.objects.create(
        created_by=author,
        updated_by=author,
        **data,
    )
    if category_ids:
        categories = ResourceCategory.objects.filter(id__in=category_ids, is_active=True)
        resource.categories.set(categories)

    logger.info(f"Resource {resource.slug} created by {author.email}")
    return resource


@transaction.atomic
def update_resource(resource: Resource, editor: User, data: Dict[str, Any]) -> Resource:
    """Update an existing resource."""
    category_ids = data.pop("categories", None)
    for field, value in data.items():
        setattr(resource, field, value)
    resource.updated_by = editor
    resource.save()

    if category_ids is not None:
        categories = ResourceCategory.objects.filter(id__in=category_ids, is_active=True)
        resource.categories.set(categories)

    logger.info(f"Resource {resource.slug} updated by {editor.email}")
    return resource


def delete_resource(resource: Resource, actor: User, hard: bool = False) -> None:
    """Soft or hard delete a resource."""
    if hard:
        resource.delete()
        logger.warning(f"Resource {resource.slug} hard deleted by {actor.email}")
    else:
        resource.soft_delete()
        logger.info(f"Resource {resource.slug} soft deleted by {actor.email}")


def publish_resource(resource: Resource, actor: User) -> Resource:
    """Publish a resource (set published_at to now if not already)."""
    if not resource.is_published:
        resource.is_published = True
        if not resource.published_at or resource.published_at > timezone.now():
            resource.published_at = timezone.now()
        resource.save()
        logger.info(f"Resource {resource.slug} published by {actor.email}")
    return resource


def unpublish_resource(resource: Resource, actor: User) -> Resource:
    """Unpublish a resource."""
    if resource.is_published:
        resource.is_published = False
        resource.unpublished_at = timezone.now()
        resource.save()
        logger.info(f"Resource {resource.slug} unpublished by {actor.email}")
    return resource


# ---------------------------------------------------------------------------
# User Progress Tracking
# ---------------------------------------------------------------------------
@transaction.atomic
def start_resource(user: User, resource: Resource) -> UserResourceProgress:
    """Mark a resource as started (create progress record if not exists)."""
    progress, created = UserResourceProgress.objects.get_or_create(
        user=user,
        resource=resource,
        defaults={
            "status": ProgressStatus.IN_PROGRESS,
            "started_at": timezone.now(),
            "progress_percent": 0,
        },
    )
    if not created and progress.status == ProgressStatus.NOT_STARTED:
        progress.status = ProgressStatus.IN_PROGRESS
        progress.started_at = timezone.now()
        progress.save()
    logger.debug(f"User {user.id} started resource {resource.slug}")
    return progress


@transaction.atomic
def update_progress(user: User, resource: Resource, progress_percent: int, status: str = None) -> UserResourceProgress:
    """Update progress percentage (0-100). Automatically completes if 100."""
    progress, _ = UserResourceProgress.objects.get_or_create(user=user, resource=resource)
    progress.progress_percent = min(100, max(0, progress_percent))
    if progress.progress_percent >= 100:
        progress.status = ProgressStatus.COMPLETED
        progress.completed_at = timezone.now()
        # Increment resource completion count
        resource.completion_count = F("completion_count") + 1
        resource.save(update_fields=["completion_count"])
        logger.info(f"User {user.id} completed resource {resource.slug}")
    elif status:
        progress.status = status
    else:
        if progress.status == ProgressStatus.NOT_STARTED:
            progress.status = ProgressStatus.IN_PROGRESS
            progress.started_at = timezone.now()
    progress.save()
    return progress


@transaction.atomic
def toggle_bookmark(user: User, resource: Resource, bookmarked: bool) -> UserResourceProgress:
    """Set or remove a bookmark on a resource."""
    progress, _ = UserResourceProgress.objects.get_or_create(user=user, resource=resource)
    if bookmarked:
        progress.status = ProgressStatus.BOOKMARKED
        progress.bookmarked_at = timezone.now()
    else:
        if progress.status == ProgressStatus.BOOKMARKED:
            progress.status = ProgressStatus.NOT_STARTED
        progress.bookmarked_at = None
    progress.save()
    return progress


def get_user_resource_progress(user: User, resource: Resource) -> Optional[UserResourceProgress]:
    """Get progress for a specific resource."""
    try:
        return UserResourceProgress.objects.get(user=user, resource=resource)
    except UserResourceProgress.DoesNotExist:
        return None


def get_user_bookmarks(user: User) -> List[UserResourceProgress]:
    """Get all bookmarked resources for a user."""
    return list(UserResourceProgress.objects.filter(
        user=user,
        status=ProgressStatus.BOOKMARKED,
    ).select_related("resource").order_by("-bookmarked_at"))


def get_user_in_progress(user: User) -> List[UserResourceProgress]:
    """Get resources in progress (not completed, not bookmarked)."""
    return list(UserResourceProgress.objects.filter(
        user=user,
        status=ProgressStatus.IN_PROGRESS,
    ).select_related("resource").order_by("-updated_at"))


# ---------------------------------------------------------------------------
# Resource Feedback
# ---------------------------------------------------------------------------
@transaction.atomic
def submit_feedback(user: User, resource: Resource, helpful: bool, comment: str = "", ip_address: str = None) -> ResourceFeedback:
    """Submit or update feedback on a resource."""
    feedback, created = ResourceFeedback.objects.update_or_create(
        user=user,
        resource=resource,
        defaults={
            "helpful": helpful,
            "comment": comment,
            "ip_address": ip_address,
        },
    )
    # Update denormalised counts on resource
    if not created:
        # Adjust counts: decrement old, increment new
        old_feedback = ResourceFeedback.objects.filter(
            user=user, resource=resource
        ).exclude(id=feedback.id).first()
        if old_feedback:
            if old_feedback.helpful:
                resource.helpful_count = F("helpful_count") - 1
            else:
                resource.not_helpful_count = F("not_helpful_count") - 1
    if helpful:
        resource.helpful_count = F("helpful_count") + 1
    else:
        resource.not_helpful_count = F("not_helpful_count") + 1
    resource.save(update_fields=["helpful_count", "not_helpful_count"])
    logger.info(f"Feedback submitted for {resource.slug} by {user.id}: helpful={helpful}")
    return feedback


# ---------------------------------------------------------------------------
# View Logging
# ---------------------------------------------------------------------------
def log_resource_view(resource: Resource, user: Optional[User], ip_address: str = None, user_agent: str = "") -> None:
    """Log a resource view and increment view count (non‑atomic for performance)."""
    ResourceView.objects.create(
        resource=resource,
        user=user if user and user.is_authenticated else None,
        ip_address=ip_address,
        user_agent=user_agent,
        viewed_at=timezone.now(),
    )
    # Increment view count (denormalised)
    Resource.objects.filter(id=resource.id).update(view_count=F("view_count") + 1)
    logger.debug(f"View logged for {resource.slug}")


# ---------------------------------------------------------------------------
# Crisis Resources & Hotlines
# ---------------------------------------------------------------------------
def get_crisis_resources(limit: int = 10) -> List[Resource]:
    """Return crisis resources that are published and available."""
    return list(Resource.objects.filter(
        is_crisis_resource=True,
        is_published=True,
        published_at__lte=timezone.now(),
        deleted_at__isnull=True,
    ).exclude(
        unpublished_at__lte=timezone.now()
    ).order_by("-featured", "-view_count")[:limit])


def get_crisis_hotlines(country_code: str = None, region: str = None) -> List[CrisisHotline]:
    """Return crisis hotlines, optionally filtered by country/region."""
    qs = CrisisHotline.objects.filter(is_active=True)
    if country_code:
        qs = qs.filter(country_code__iexact=country_code)
    if region:
        qs = qs.filter(region__icontains=region)
    return list(qs.order_by("sort_order"))


# ---------------------------------------------------------------------------
# Resource Collections
# ---------------------------------------------------------------------------
@transaction.atomic
def create_collection(creator: User, data: Dict[str, Any]) -> ResourceCollection:
    """Create a new resource collection."""
    collection = ResourceCollection.objects.create(**data)
    logger.info(f"Collection {collection.slug} created by {creator.email}")
    return collection


def add_resource_to_collection(collection: ResourceCollection, resource_id: UUID, sort_order: int = 0) -> CollectionResource:
    """Add a resource to a collection with ordering."""
    try:
        resource = Resource.objects.get(id=resource_id)
    except Resource.DoesNotExist:
        raise ValidationError({"resource_id": "Resource not found."})
    collection_resource, created = CollectionResource.objects.get_or_create(
        collection=collection,
        resource=resource,
        defaults={"sort_order": sort_order},
    )
    if not created:
        collection_resource.sort_order = sort_order
        collection_resource.save()
    return collection_resource


def remove_resource_from_collection(collection: ResourceCollection, resource_id: UUID) -> None:
    """Remove a resource from a collection."""
    CollectionResource.objects.filter(collection=collection, resource_id=resource_id).delete()


def reorder_collection_resources(collection: ResourceCollection, resource_order: List[Tuple[UUID, int]]) -> None:
    """Bulk update sort order for resources in a collection."""
    for resource_id, sort_order in resource_order:
        CollectionResource.objects.filter(
            collection=collection, resource_id=resource_id
        ).update(sort_order=sort_order)


# ---------------------------------------------------------------------------
# Dashboard Summary (Admin)
# ---------------------------------------------------------------------------
def get_resource_dashboard_summary() -> Dict[str, Any]:
    """Aggregated stats for resource admin dashboard."""
    now = timezone.now()
    total_resources = Resource.objects.filter(deleted_at__isnull=True).count()
    published_resources = Resource.objects.filter(
        is_published=True,
        published_at__lte=now,
        deleted_at__isnull=True,
    ).exclude(
        unpublished_at__lte=now
    ).count()
    crisis_resources = Resource.objects.filter(
        is_crisis_resource=True,
        deleted_at__isnull=True,
    ).count()
    total_views = ResourceView.objects.count()
    total_completions = Resource.objects.aggregate(total=Sum("completion_count"))["total"] or 0

    # Average helpful percentage
    avg_helpful = ResourceFeedback.objects.aggregate(
        avg=Avg("helpful")
    )["avg"] or 0
    avg_helpful_percentage = round(float(avg_helpful) * 100, 1)

    top_resources = Resource.objects.filter(
        deleted_at__isnull=True
    ).order_by("-view_count")[:5]

    return {
        "total_resources": total_resources,
        "published_resources": published_resources,
        "crisis_resources": crisis_resources,
        "total_views": total_views,
        "total_completions": total_completions,
        "avg_helpful_percentage": avg_helpful_percentage,
        "top_resources": top_resources,
    }


# ---------------------------------------------------------------------------
# Search & Filter Helpers
# ---------------------------------------------------------------------------
def search_resources(
    query: str = "",
    resource_type: Optional[str] = None,
    topic: Optional[str] = None,
    category_id: Optional[UUID] = None,
    audience: Optional[str] = None,
    is_crisis: Optional[bool] = None,
    limit: int = 20,
) -> List[Resource]:
    """Search and filter resources."""
    qs = Resource.objects.filter(
        is_published=True,
        published_at__lte=timezone.now(),
        deleted_at__isnull=True,
    ).exclude(
        unpublished_at__lte=timezone.now()
    ).distinct()

    if query:
        qs = qs.filter(
            Q(title__icontains=query) |
            Q(summary__icontains=query) |
            Q(content__icontains=query)
        )
    if resource_type:
        qs = qs.filter(resource_type=resource_type)
    if topic:
        qs = qs.filter(topics__contains=[topic])
    if category_id:
        qs = qs.filter(categories__id=category_id)
    if audience:
        qs = qs.filter(audience__in=[audience, Audience.BOTH])
    if is_crisis is not None:
        qs = qs.filter(is_crisis_resource=is_crisis)

    return list(qs.order_by("-featured", "-view_count")[:limit])