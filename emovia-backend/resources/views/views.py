"""
resources/views/views.py

REST API endpoints for resource management.

Access:
    - Clients/Peers: view published resources, track progress, submit feedback
    - Admin: full CRUD on resources, categories, collections, hotlines

Endpoints:
    Public:
        GET    /api/resources/categories/                      – list categories
        GET    /api/resources/categories/<slug>/               – category detail
        GET    /api/resources/                                 – list resources (filterable)
        GET    /api/resources/<slug>/                          – resource detail
        GET    /api/resources/crisis/                          – crisis resources + hotlines
        POST   /api/resources/<slug>/view/                     – log view
        POST   /api/resources/<slug>/progress/                 – update progress
        POST   /api/resources/<slug>/bookmark/                 – toggle bookmark
        POST   /api/resources/<slug>/feedback/                 – submit feedback
        GET    /api/resources/my/progress/                     – user's in-progress resources
        GET    /api/resources/my/bookmarks/                    – user's bookmarks

    Admin:
        POST   /api/resources/admin/categories/                – create category
        PATCH  /api/resources/admin/categories/<id>/           – update category
        DELETE /api/resources/admin/categories/<id>/           – delete category
        POST   /api/resources/admin/resources/                 – create resource
        PATCH  /api/resources/admin/resources/<id>/            – update resource
        DELETE /api/resources/admin/resources/<id>/            – delete resource
        POST   /api/resources/admin/resources/<id>/publish/    – publish
        POST   /api/resources/admin/resources/<id>/unpublish/  – unpublish
        GET    /api/resources/admin/collections/               – list collections
        POST   /api/resources/admin/collections/               – create collection
        POST   /api/resources/admin/collections/<id>/add/      – add resource
        POST   /api/resources/admin/collections/<id>/remove/   – remove resource
        GET    /api/resources/admin/hotlines/                  – list hotlines
        POST   /api/resources/admin/hotlines/                  – create hotline
        GET    /api/resources/admin/dashboard/                 – summary stats
"""

from __future__ import annotations

import logging
from uuid import UUID

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, IsAdminUser, AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet, ReadOnlyModelViewSet, GenericViewSet
from rest_framework.pagination import PageNumberPagination

from resources.models import (
    ResourceCategory,
    Resource,
    UserResourceProgress,
    ResourceCollection,
    CrisisHotline,
)
from resources.serializers import (
    ResourceCategorySerializer,
    ResourceCategoryCreateSerializer,
    ResourceListSerializer,
    ResourceDetailSerializer,
    ResourceCreateSerializer,
    ResourceUpdateSerializer,
    UserResourceProgressSerializer,
    ProgressUpdateSerializer,
    BookmarkToggleSerializer,
    ResourceFeedbackCreateSerializer,
    ResourceCollectionSerializer,
    ResourceCollectionCreateSerializer,
    ResourceCollectionAddResourceSerializer,
    CrisisHotlineSerializer,
    CrisisHotlineListSerializer,
    ResourceDashboardSummarySerializer,
)
from resources.services.resource_service import (
    create_resource,
    update_resource,
    delete_resource,
    publish_resource,
    unpublish_resource,
    start_resource,
    update_progress,
    toggle_bookmark,
    submit_feedback,
    log_resource_view,
    get_user_resource_progress,
    get_user_bookmarks,
    get_user_in_progress,
    get_crisis_resources,
    get_crisis_hotlines,
    get_resource_dashboard_summary,
    create_collection,
    add_resource_to_collection,
    remove_resource_from_collection,
    search_resources,
)
from users.permissions import IsAdminUser as IsAdmin

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------
class ResourcePagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ---------------------------------------------------------------------------
# Category ViewSet (read‑only for users, full CRUD for admin)
# ---------------------------------------------------------------------------
class CategoryViewSet(ModelViewSet):
    queryset = ResourceCategory.objects.filter(is_active=True)
    lookup_field = "slug"
    pagination_class = ResourcePagination

    def get_permissions(self):
        if self.action in ["create", "update", "partial_update", "destroy"]:
            return [IsAdmin()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return ResourceCategoryCreateSerializer
        return ResourceCategorySerializer


# ---------------------------------------------------------------------------
# Resource ViewSet
# ---------------------------------------------------------------------------
class ResourceViewSet(GenericViewSet):
    queryset = Resource.objects.filter(deleted_at__isnull=True)
    lookup_field = "slug"
    pagination_class = ResourcePagination

    def get_permissions(self):
        if self.action in ["create", "update", "partial_update", "destroy", "publish", "unpublish"]:
            return [IsAdmin()]
        return [IsAuthenticated()]

    def get_serializer_class(self):
        if self.action == "list":
            return ResourceListSerializer
        if self.action in ["create"]:
            return ResourceCreateSerializer
        if self.action in ["update", "partial_update"]:
            return ResourceUpdateSerializer
        return ResourceDetailSerializer

    def list(self, request):
        """List resources with filters."""
        # Resolve category slug → ID if provided
        category_id = None
        category_slug = request.query_params.get("category")
        if category_slug:
            try:
                category_id = ResourceCategory.objects.get(slug=category_slug).id
            except ResourceCategory.DoesNotExist:
                return Response({"count": 0, "next": None, "previous": None, "results": []})

        qs = search_resources(
            query=request.query_params.get("q", ""),
            resource_type=request.query_params.get("type"),
            topic=request.query_params.get("topic"),
            category_id=category_id,
            audience=request.user.role if request.user.is_authenticated else "client",
            is_crisis=request.query_params.get("crisis") == "true",
            limit=100,
        )
        paginator = ResourcePagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = ResourceListSerializer(page, many=True, context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    def retrieve(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        if not resource.is_available and not request.user.is_staff:
            return Response({"detail": "Resource not available."}, status=status.HTTP_404_NOT_FOUND)
        serializer = ResourceDetailSerializer(resource, context={"request": request})
        return Response(serializer.data)

    # Admin actions
    def create(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        resource = create_resource(request.user, serializer.validated_data)
        return Response(ResourceDetailSerializer(resource).data, status=status.HTTP_201_CREATED)

    def update(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        serializer = self.get_serializer(resource, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = update_resource(resource, request.user, serializer.validated_data)
        return Response(ResourceDetailSerializer(updated).data)

    def destroy(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        delete_resource(resource, request.user, hard=request.query_params.get("hard") == "true")
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="publish")
    def publish(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        publish_resource(resource, request.user)
        return Response({"detail": "Resource published."})

    @action(detail=True, methods=["post"], url_path="unpublish")
    def unpublish(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        unpublish_resource(resource, request.user)
        return Response({"detail": "Resource unpublished."})

    # User actions
    @action(detail=True, methods=["post"], url_path="view")
    def log_view(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        log_resource_view(
            resource,
            user=request.user,
            ip_address=self._get_client_ip(request),
            user_agent=request.META.get("HTTP_USER_AGENT", ""),
        )
        return Response({"detail": "View recorded."})

    @action(detail=True, methods=["post"], url_path="progress")
    def update_progress(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        serializer = ProgressUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        progress = update_progress(
            request.user,
            resource,
            progress_percent=serializer.validated_data.get("progress_percent", 0),
            status=serializer.validated_data.get("status"),
        )
        return Response(UserResourceProgressSerializer(progress).data)

    @action(detail=True, methods=["post"], url_path="bookmark")
    def toggle_bookmark(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        serializer = BookmarkToggleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        progress = toggle_bookmark(request.user, resource, serializer.validated_data["bookmarked"])
        return Response({"bookmarked": progress.status == "bookmarked"})

    @action(detail=True, methods=["post"], url_path="feedback")
    def submit_feedback(self, request, slug: str):
        resource = get_object_or_404(Resource, slug=slug, deleted_at__isnull=True)
        serializer = ResourceFeedbackCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        feedback = submit_feedback(
            request.user,
            resource,
            helpful=serializer.validated_data["helpful"],
            comment=serializer.validated_data.get("comment", ""),
            ip_address=self._get_client_ip(request),
        )
        return Response({"detail": "Feedback submitted."})

    def _get_client_ip(self, request):
        x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
        if x_forwarded_for:
            return x_forwarded_for.split(",")[0]
        return request.META.get("REMOTE_ADDR")

    # My resources (user-specific)
    @action(detail=False, methods=["get"], url_path="my/progress")
    def my_progress(self, request):
        progress_list = get_user_in_progress(request.user)
        serializer = UserResourceProgressSerializer(progress_list, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="my/bookmarks")
    def my_bookmarks(self, request):
        bookmarks = get_user_bookmarks(request.user)
        serializer = UserResourceProgressSerializer(bookmarks, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["get"], url_path="crisis")
    def crisis(self, request):
        resources = get_crisis_resources()
        country = request.query_params.get("country", "")
        hotlines = get_crisis_hotlines(country_code=country)
        return Response({
            "resources": ResourceListSerializer(resources, many=True).data,
            "hotlines": CrisisHotlineListSerializer(hotlines, many=True).data,
        })


# ---------------------------------------------------------------------------
# Collection ViewSet (admin)
# ---------------------------------------------------------------------------
class CollectionViewSet(ModelViewSet):
    permission_classes = [IsAdmin]
    queryset = ResourceCollection.objects.all()
    lookup_field = "slug"
    pagination_class = ResourcePagination

    def get_serializer_class(self):
        if self.action in ["create", "update", "partial_update"]:
            return ResourceCollectionCreateSerializer
        return ResourceCollectionSerializer

    @action(detail=True, methods=["post"], url_path="add")
    def add_resource(self, request, slug: str):
        collection = self.get_object()
        serializer = ResourceCollectionAddResourceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        add_resource_to_collection(
            collection,
            serializer.validated_data["resource_id"],
            serializer.validated_data.get("sort_order", 0),
        )
        return Response({"detail": "Resource added to collection."})

    @action(detail=True, methods=["post"], url_path="remove")
    def remove_resource(self, request, slug: str):
        collection = self.get_object()
        resource_id = request.data.get("resource_id")
        if not resource_id:
            return Response({"detail": "resource_id required."}, status=status.HTTP_400_BAD_REQUEST)
        remove_resource_from_collection(collection, UUID(resource_id))
        return Response({"detail": "Resource removed from collection."})


# ---------------------------------------------------------------------------
# Crisis Hotline ViewSet (admin)
# ---------------------------------------------------------------------------
class CrisisHotlineViewSet(ModelViewSet):
    permission_classes = [IsAdmin]
    queryset = CrisisHotline.objects.filter(is_active=True)
    serializer_class = CrisisHotlineSerializer
    pagination_class = ResourcePagination
    filterset_fields = ["country_code", "is_active"]


# ---------------------------------------------------------------------------
# Dashboard Summary View (admin)
# ---------------------------------------------------------------------------
class ResourceDashboardView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        summary = get_resource_dashboard_summary()
        serializer = ResourceDashboardSummarySerializer(summary)
        return Response(serializer.data)