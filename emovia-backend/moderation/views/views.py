"""
moderation/views/views.py

Moderation REST API endpoints.

Access:
    - Client users can submit reports, view their own reports, and request appeals.
    - Admin/staff users have full access to reports, flags, user moderation, and content blocking.

Endpoints:
    User endpoints:
        POST   /api/moderation/reports/                     – submit report
        GET    /api/moderation/reports/                     – list my reports
        GET    /api/moderation/reports/<uuid:pk>/           – get report detail
        GET    /api/moderation/my-restrictions/             – get my active bans/mutes/warnings
        POST   /api/moderation/appeals/<uuid:history_id>/   – request appeal

    Admin endpoints:
        GET    /api/moderation/admin/reports/               – list all reports (pending first)
        PATCH  /api/moderation/admin/reports/<uuid:pk>/     – resolve report
        GET    /api/moderation/admin/flags/                 – list flags (unresolved first)
        PATCH  /api/moderation/admin/flags/<uuid:pk>/       – resolve flag
        GET    /api/moderation/admin/user-history/<uuid:user_id>/ – get user moderation history
        POST   /api/moderation/admin/warn/                  – issue warning
        POST   /api/moderation/admin/ban/                   – issue ban
        POST   /api/moderation/admin/mute/                  – issue mute
        POST   /api/moderation/admin/appeals/<uuid:history_id>/resolve/ – resolve appeal
        POST   /api/moderation/admin/block-content/         – block content hash
        GET    /api/moderation/admin/summary/               – dashboard summary

    Internal (service) endpoints:
        POST   /api/moderation/internal/flag/               – create automated flag (AI/keyword service)
"""

import logging
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.pagination import PageNumberPagination

from moderation.models import (
    ContentReport,
    ModerationFlag,
    UserModerationHistory,
)
from moderation.serializers import (
    ContentReportSerializer,
    ContentReportCreateSerializer,
    ContentReportAdminSerializer,
    ModerationFlagSerializer,
    UserModerationHistorySerializer,
    UserModerationHistoryAdminSerializer,
    ModerationFlagResolveSerializer,
    AppealRequestSerializer,
    AppealResolveSerializer,
    BlockedContentHashCreateSerializer,
    BlockedContentHashSerializer,
    ModerationSummarySerializer,
)
from moderation.services.moderation_service import (
    submit_report,
    create_flag,
    resolve_report,
    resolve_flag,
    issue_warning,
    issue_ban,
    issue_mute,
    process_appeal,
    resolve_appeal,
    block_content,
    get_user_active_restrictions,
    get_moderation_summary,
)
from users.permissions import IsActiveUser, IsAdminUser  # adjust as needed

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------
class ModerationPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


# ---------------------------------------------------------------------------
# User endpoints
# ---------------------------------------------------------------------------

class ReportListView(APIView):
    """
    POST /api/moderation/reports/ – submit a report
    GET  /api/moderation/reports/ – list my own reports
    """
    permission_classes = [IsAuthenticated, IsActiveUser]

    def post(self, request):
        serializer = ContentReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        report = submit_report(request.user, serializer.validated_data)
        return Response(
            ContentReportSerializer(report).data,
            status=status.HTTP_201_CREATED
        )

    def get(self, request):
        qs = ContentReport.objects.filter(reporter=request.user).order_by("-created_at")
        paginator = ModerationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = ContentReportSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class ReportDetailView(APIView):
    """
    GET /api/moderation/reports/<uuid:pk>/
    """
    permission_classes = [IsAuthenticated, IsActiveUser]

    def get(self, request, pk: UUID):
        try:
            report = ContentReport.objects.get(id=pk, reporter=request.user)
        except ContentReport.DoesNotExist:
            return Response(
                {"detail": "Report not found."},
                status=status.HTTP_404_NOT_FOUND
            )
        serializer = ContentReportSerializer(report)
        return Response(serializer.data)


class MyRestrictionsView(APIView):
    """
    GET /api/moderation/my-restrictions/
    """
    permission_classes = [IsAuthenticated, IsActiveUser]

    def get(self, request):
        restrictions = get_user_active_restrictions(request.user)
        return Response(restrictions, status=status.HTTP_200_OK)


class AppealRequestView(APIView):
    """
    POST /api/moderation/appeals/<uuid:history_id>/
    """
    permission_classes = [IsAuthenticated, IsActiveUser]

    def post(self, request, history_id: UUID):
        serializer = AppealRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            process_appeal(history_id, request.user, serializer.validated_data["reason"])
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"detail": "Appeal submitted."}, status=status.HTTP_202_ACCEPTED)


# ---------------------------------------------------------------------------
# Admin endpoints
# ---------------------------------------------------------------------------

class AdminReportListView(APIView):
    """
    GET  /api/moderation/admin/reports/ – list all reports (pending first)
    PATCH /api/moderation/admin/reports/<uuid:pk>/ – resolve report
    """
    permission_classes = [IsAdminUser]

    def get(self, request):
        qs = ContentReport.objects.order_by("status", "-created_at")
        paginator = ModerationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = ContentReportAdminSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def patch(self, request, pk: UUID):
        action = request.data.get("action")
        note = request.data.get("note", "")
        if action not in ["dismiss", "warn", "ban", "mute", "escalate"]:
            return Response(
                {"detail": "Invalid action. Must be one of: dismiss, warn, ban, mute, escalate."},
                status=status.HTTP_400_BAD_REQUEST
            )
        try:
            report = resolve_report(pk, request.user, action, note)
        except Exception as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ContentReportAdminSerializer(report).data)


class AdminFlagListView(APIView):
    """
    GET  /api/moderation/admin/flags/ – list flags (unresolved first)
    PATCH /api/moderation/admin/flags/<uuid:pk>/ – resolve flag
    """
    permission_classes = [IsAdminUser]

    def get(self, request):
        qs = ModerationFlag.objects.order_by("resolved", "-severity", "-created_at")
        paginator = ModerationPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        serializer = ModerationFlagSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def patch(self, request, pk: UUID):
        serializer = ModerationFlagResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        flag = resolve_flag(pk, request.user)
        return Response(ModerationFlagSerializer(flag).data)


class AdminUserHistoryView(APIView):
    """
    GET /api/moderation/admin/user-history/<uuid:user_id>/
    """
    permission_classes = [IsAdminUser]

    def get(self, request, user_id: UUID):
        qs = UserModerationHistory.objects.filter(user_id=user_id).order_by("-issued_at")
        serializer = UserModerationHistoryAdminSerializer(qs, many=True)
        return Response(serializer.data)


class AdminWarnView(APIView):
    """
    POST /api/moderation/admin/warn/
    Body: {"user_id": "uuid", "reason_code": "harassment", "reason_text": "...", "duration_days": null}
    """
    permission_classes = [IsAdminUser]

    def post(self, request):
        user_id = request.data.get("user_id")
        reason_code = request.data.get("reason_code", "other")
        reason_text = request.data.get("reason_text", "")
        duration_days = request.data.get("duration_days")
        from users.models import User
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        history = issue_warning(
            user=user,
            issued_by=request.user,
            reason_code=reason_code,
            reason_text=reason_text,
            duration_days=duration_days,
        )
        return Response(UserModerationHistoryAdminSerializer(history).data, status=status.HTTP_201_CREATED)


class AdminBanView(APIView):
    """
    POST /api/moderation/admin/ban/
    Body: {"user_id": "uuid", "reason_code": "harassment", "reason_text": "...", "duration_days": 7}
    """
    permission_classes = [IsAdminUser]

    def post(self, request):
        user_id = request.data.get("user_id")
        reason_code = request.data.get("reason_code", "other")
        reason_text = request.data.get("reason_text", "")
        duration_days = request.data.get("duration_days", 7)
        from users.models import User
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        history = issue_ban(
            user=user,
            issued_by=request.user,
            reason_code=reason_code,
            reason_text=reason_text,
            duration_days=duration_days,
        )
        return Response(UserModerationHistoryAdminSerializer(history).data, status=status.HTTP_201_CREATED)


class AdminMuteView(APIView):
    """
    POST /api/moderation/admin/mute/
    Body: {"user_id": "uuid", "reason_code": "harassment", "reason_text": "...", "duration_days": 3}
    """
    permission_classes = [IsAdminUser]

    def post(self, request):
        user_id = request.data.get("user_id")
        reason_code = request.data.get("reason_code", "other")
        reason_text = request.data.get("reason_text", "")
        duration_days = request.data.get("duration_days", 3)
        from users.models import User
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)
        history = issue_mute(
            user=user,
            issued_by=request.user,
            reason_code=reason_code,
            reason_text=reason_text,
            duration_days=duration_days,
        )
        return Response(UserModerationHistoryAdminSerializer(history).data, status=status.HTTP_201_CREATED)


class AdminResolveAppealView(APIView):
    """
    POST /api/moderation/admin/appeals/<uuid:history_id>/resolve/
    Body: {"approved": true, "decision_note": "..."}
    """
    permission_classes = [IsAdminUser]

    def post(self, request, history_id: UUID):
        serializer = AppealResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        history = resolve_appeal(
            history_id=history_id,
            moderator=request.user,
            approved=serializer.validated_data["approved"],
            decision_note=serializer.validated_data.get("decision_note", ""),
        )
        return Response(UserModerationHistoryAdminSerializer(history).data)


class AdminBlockContentView(APIView):
    """
    POST /api/moderation/admin/block-content/
    Body: {"content_type": "message", "raw_content": "bad word", "reason": "...", "expires_days": 30}
    """
    permission_classes = [IsAdminUser]

    def post(self, request):
        serializer = BlockedContentHashCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        blocked = block_content(
            raw_content=serializer.validated_data["raw_content"],
            content_type=serializer.validated_data["content_type"],
            reason=serializer.validated_data["reason"],
            added_by=request.user,
            expires_days=serializer.validated_data.get("expires_days"),
        )
        return Response(BlockedContentHashSerializer(blocked).data, status=status.HTTP_201_CREATED)


class AdminSummaryView(APIView):
    """
    GET /api/moderation/admin/summary/
    """
    permission_classes = [IsAdminUser]

    def get(self, request):
        summary = get_moderation_summary()
        serializer = ModerationSummarySerializer(summary)
        return Response(serializer.data)


# ---------------------------------------------------------------------------
# Internal endpoints (for AI or keyword service)
# ---------------------------------------------------------------------------

class InternalFlagCreateView(APIView):
    """
    POST /api/moderation/internal/flag/
    Body: {
        "user_id": "uuid",
        "source": "ai_model|keyword|heuristic",
        "severity": "low|medium|high|critical",
        "message_id": "uuid",
        "session_id": "uuid",
        "rule_name": "string",
        "confidence": 0.95,
        "matched_terms": ["term1", "term2"],
        "metadata": {}
    }
    """
    permission_classes = [IsAdminUser]  # or custom internal auth

    def post(self, request):
        user_id = request.data.get("user_id")
        source = request.data.get("source")
        severity = request.data.get("severity")
        message_id = request.data.get("message_id")
        session_id = request.data.get("session_id")
        rule_name = request.data.get("rule_name", "")
        confidence = request.data.get("confidence")
        matched_terms = request.data.get("matched_terms", [])
        metadata = request.data.get("metadata", {})

        from users.models import User
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=status.HTTP_404_NOT_FOUND)

        flag = create_flag(
            user=user,
            source=source,
            severity=severity,
            message_id=message_id,
            session_id=session_id,
            rule_name=rule_name,
            confidence=confidence,
            matched_terms=matched_terms,
            metadata=metadata,
        )
        return Response(ModerationFlagSerializer(flag).data, status=status.HTTP_201_CREATED)