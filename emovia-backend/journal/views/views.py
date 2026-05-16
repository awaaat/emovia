"""
journal/views.py

REST API endpoints for the journal app.

All endpoints require authentication and are restricted to CLIENT users only.
Peers and staff cannot access journal data.

Permissions:
    - IsAuthenticated
    - IsClientUser (custom permission – checks user.role == 'client')

Endpoints:
    GET    /api/journal/settings/                 – get client's journal settings
    PATCH  /api/journal/settings/                 – update settings

    GET    /api/journal/entries/                  – list entries (paginated, filterable)
    POST   /api/journal/entries/                  – create entry
    GET    /api/journal/entries/<uuid:pk>/        – retrieve entry
    PUT    /api/journal/entries/<uuid:pk>/        – full update entry
    PATCH  /api/journal/entries/<uuid:pk>/        – partial update entry
    DELETE /api/journal/entries/<uuid:pk>/        – soft-delete entry
    POST   /api/journal/entries/<uuid:pk>/reflect/ – request AI reflection

    GET    /api/journal/tags/                     – list tags
    POST   /api/journal/tags/                     – create tag
    PATCH  /api/journal/tags/<uuid:pk>/           – update tag
    DELETE /api/journal/tags/<uuid:pk>/           – archive tag

    GET    /api/journal/moods/                    – list mood logs (filterable)
    POST   /api/journal/moods/                    – log mood
    GET    /api/journal/moods/trend/              – mood trend chart data

    GET    /api/journal/stats/                    – aggregate stats (root)
    GET    /api/journal/streak/                   – streak info (root)

    GET    /api/journal/prompts/                  – list prompts (filterable)
    GET    /api/journal/prompts/daily/            – get daily prompt
"""

from __future__ import annotations

import logging
from typing import Optional
from uuid import UUID

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.exceptions import PermissionDenied, ValidationError, MethodNotAllowed

from journal.models import JournalEntry, JournalTag, JournalPrompt, MoodLog
from journal.serializers import (
    JournalSettingsSerializer,
    JournalSettingsUpdateSerializer,
    JournalEntryListSerializer,
    JournalEntryDetailSerializer,
    JournalEntryCreateSerializer,
    JournalEntryUpdateSerializer,
    JournalTagSerializer,
    JournalTagCreateSerializer,
    MoodLogSerializer,
    MoodLogCreateSerializer,
    MoodTrendSerializer,
    JournalStatsSerializer,
    JournalStreakSerializer,
    JournalPromptSerializer,
    EntryFilterParamsSerializer,
    MoodFilterParamsSerializer,
)
from journal.services import journal_service
from journal.services.ai_service import process_ai_reflection

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Custom permissions
# ---------------------------------------------------------------------------
class IsClientUser(permissions.BasePermission):
    """Allow access only to users with role 'client'."""
    def has_permission(self, request, view):
        return request.user.is_authenticated and getattr(request.user, 'role', None) == 'client'


# ---------------------------------------------------------------------------
# ViewSets
# ---------------------------------------------------------------------------

class JournalSettingsViewSet(viewsets.GenericViewSet):
    """
    Manage journal settings for the authenticated client.
    """
    permission_classes = [IsAuthenticated, IsClientUser]
    serializer_class = JournalSettingsSerializer

    def get_object(self):
        return journal_service.get_or_create_settings(self.request.user)

    def list(self, request):
        """GET /api/journal/settings/"""
        settings = self.get_object()
        serializer = self.get_serializer(settings)
        return Response(serializer.data)

    def partial_update(self, request, pk=None):
        """PATCH /api/journal/settings/"""
        settings = self.get_object()
        serializer = JournalSettingsUpdateSerializer(
            settings, data=request.data, partial=True
        )
        serializer.is_valid(raise_exception=True)
        updated = journal_service.update_settings(request.user, serializer.validated_data)
        return Response(JournalSettingsSerializer(updated).data)


class JournalEntryViewSet(viewsets.GenericViewSet):
    """
    CRUD operations on journal entries.
    """
    permission_classes = [IsAuthenticated, IsClientUser]
    lookup_field = 'id'

    def get_queryset(self):
        return journal_service.list_entries(self.request.user, {})

    def list(self, request):
        """List entries with pagination and filters."""
        filter_serializer = EntryFilterParamsSerializer(data=request.query_params)
        filter_serializer.is_valid(raise_exception=True)
        filters = filter_serializer.validated_data

        qs = journal_service.list_entries(request.user, filters)

        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = JournalEntryListSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)

        serializer = JournalEntryListSerializer(qs, many=True)
        return Response(serializer.data)

    def create(self, request):
        """Create a new journal entry."""
        serializer = JournalEntryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        entry = journal_service.create_entry(request.user, serializer.validated_data)
        response_serializer = JournalEntryDetailSerializer(entry)
        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED
        )

    def retrieve(self, request, id: UUID):
        """Get a single entry (full detail)."""
        entry = journal_service.get_entry_for_client(str(id), request.user)
        serializer = JournalEntryDetailSerializer(entry)
        return Response(serializer.data)

    def update(self, request, id: UUID):
        """Full update of an entry."""
        entry = journal_service.get_entry_for_client(str(id), request.user)
        serializer = JournalEntryUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        updated = journal_service.update_entry(entry, serializer.validated_data)
        response_serializer = JournalEntryDetailSerializer(updated)
        return Response(response_serializer.data)

    def partial_update(self, request, id: UUID):
        """Partial update of an entry."""
        entry = journal_service.get_entry_for_client(str(id), request.user)
        serializer = JournalEntryUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = journal_service.update_entry(entry, serializer.validated_data)
        response_serializer = JournalEntryDetailSerializer(updated)
        return Response(response_serializer.data)

    def destroy(self, request, id: UUID):
        """Soft-delete an entry."""
        entry = journal_service.get_entry_for_client(str(id), request.user)
        journal_service.delete_entry(entry)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='reflect')
    def request_reflection(self, request, id: UUID):
        """Request an AI reflection for this entry."""
        entry = journal_service.get_entry_for_client(str(id), request.user)
        try:
            updated = journal_service.request_ai_reflection(entry, request.user)
            return Response({"status": "requested", "entry_id": str(updated.id)})
        except (PermissionDenied, ValidationError) as e:
            return Response(
                {"detail": str(e)},
                status=status.HTTP_403_FORBIDDEN if isinstance(e, PermissionDenied) else status.HTTP_400_BAD_REQUEST
            )


class JournalTagViewSet(viewsets.GenericViewSet):
    """
    Manage custom tags.
    """
    permission_classes = [IsAuthenticated, IsClientUser]
    lookup_field = 'id'

    def get_queryset(self):
        return journal_service.list_tags(self.request.user, include_archived=False)

    def list(self, request):
        # Accept both ?archived= (frontend) and ?include_archived= (legacy)
        archived_param = (
            request.query_params.get('include_archived')
            or request.query_params.get('archived')
            or 'false'
        )
        include_archived = archived_param.lower() == 'true'
        qs = journal_service.list_tags(request.user, include_archived=include_archived)
        serializer = JournalTagSerializer(qs, many=True)
        return Response(serializer.data)

    def create(self, request):
        serializer = JournalTagCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tag = journal_service.create_tag(request.user, serializer.validated_data)
        return Response(JournalTagSerializer(tag).data, status=status.HTTP_201_CREATED)

    def update(self, request, id: UUID):
        tag = journal_service.get_tag_for_client(str(id), request.user)
        serializer = JournalTagSerializer(tag, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = journal_service.update_tag(tag, serializer.validated_data)
        return Response(JournalTagSerializer(updated).data)

    def partial_update(self, request, id: UUID):
        """Alias for update."""
        return self.update(request, id)

    def destroy(self, request, id: UUID):
        tag = journal_service.get_tag_for_client(str(id), request.user)
        journal_service.archive_tag(tag)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MoodLogViewSet(viewsets.GenericViewSet):
    """
    Log and retrieve mood entries.
    """
    permission_classes = [IsAuthenticated, IsClientUser]

    def list(self, request):
        filter_serializer = MoodFilterParamsSerializer(data=request.query_params)
        filter_serializer.is_valid(raise_exception=True)
        filters = filter_serializer.validated_data

        qs = journal_service.list_mood_logs(request.user, filters)
        page = self.paginate_queryset(qs)
        if page is not None:
            serializer = MoodLogSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = MoodLogSerializer(qs, many=True)
        return Response(serializer.data)

    def create(self, request):
        serializer = MoodLogCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mood_log = journal_service.log_mood(request.user, serializer.validated_data)
        return Response(MoodLogSerializer(mood_log).data, status=status.HTTP_201_CREATED)

    def update(self, request, pk=None):
        """Update a mood log."""
        try:
            mood_log = get_object_or_404(MoodLog, id=pk, client=request.user)
        except (ValueError, TypeError):
            return Response({"detail": "Invalid mood log ID."}, status=status.HTTP_400_BAD_REQUEST)
        
        serializer = MoodLogSerializer(mood_log, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def destroy(self, request, pk=None):
        """Delete a mood log."""
        try:
            mood_log = get_object_or_404(MoodLog, id=pk, client=request.user)
        except (ValueError, TypeError):
            return Response({"detail": "Invalid mood log ID."}, status=status.HTTP_400_BAD_REQUEST)
        
        mood_log.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'])
    def trend(self, request):
        days = request.query_params.get('days', 30)
        try:
            days = int(days)
            days = min(max(days, 7), 90)  # clamp between 7 and 90
        except ValueError:
            days = 30
        data = journal_service.mood_trend(request.user, days=days)
        serializer = MoodTrendSerializer(data, many=True)
        return Response(serializer.data)


class JournalStatsViewSet(viewsets.GenericViewSet):
    """
    Aggregate statistics for the journal home screen.
    """
    permission_classes = [IsAuthenticated, IsClientUser]

    @action(detail=False, methods=['get'], url_path='stats')
    def stats_action(self, request):
        """GET /api/journal/stats/stats/ - internal endpoint"""
        data = journal_service.get_stats(request.user)
        serializer = JournalStatsSerializer(data)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='streak')
    def streak_action(self, request):
        """GET /api/journal/stats/streak/ - internal endpoint"""
        streak = journal_service.get_or_create_streak(request.user)
        serializer = JournalStreakSerializer(streak)
        return Response(serializer.data)


class JournalPromptViewSet(viewsets.GenericViewSet):
    """
    List curated prompts.
    """
    permission_classes = [IsAuthenticated, IsClientUser]
    serializer_class = JournalPromptSerializer

    def list(self, request):
        category = request.query_params.get('category')
        after_session = request.query_params.get('for_after_session', 'false').lower() == 'true'
        featured = request.query_params.get('featured', 'false').lower() == 'true'
        limit = request.query_params.get('limit', 10)
        try:
            limit = int(limit)
            limit = min(limit, 50)
        except ValueError:
            limit = 10

        qs = journal_service.list_prompts(
            category=category,
            for_after_session=after_session,
            featured_only=featured,
            limit=limit,
        )
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='daily')
    def daily(self, request):
        prompt = journal_service.get_daily_prompt(request.user)
        if not prompt:
            return Response({"detail": "No prompts available."}, status=status.HTTP_404_NOT_FOUND)
        serializer = self.get_serializer(prompt)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Root views to satisfy the frontend's expectation of /stats/ and /streak/
# ---------------------------------------------------------------------------

class JournalStatsRootView(APIView):
    """
    GET /api/journal/stats/
    Returns aggregated journal statistics.
    """
    permission_classes = [IsAuthenticated, IsClientUser]

    def get(self, request):
        data = journal_service.get_stats(request.user)
        serializer = JournalStatsSerializer(data)
        return Response(serializer.data)


class JournalStreakRootView(APIView):
    """
    GET /api/journal/streak/
    Returns streak information.
    """
    permission_classes = [IsAuthenticated, IsClientUser]

    def get(self, request):
        streak = journal_service.get_or_create_streak(request.user)
        serializer = JournalStreakSerializer(streak)
        return Response(serializer.data)