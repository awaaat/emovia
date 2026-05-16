"""
matching/views.py

POST /api/matching/match/                         — request a peer match
POST /api/matching/sessions/<id>/accept/          — peer accepts match
GET  /api/matching/sessions/<id>/                 — session status (poll)
GET  /api/matching/client/queue/                  — client active queue
GET  /api/sessions/client/upcoming/               — client session list
GET  /api/sessions/peer/upcoming/                 — peer session list
GET  /api/sessions/<id>/join/                     — get room URL
POST /api/sessions/<id>/feedback/                 — submit feedback
POST /api/matching/sessions/<id>/cancel/          — client cancels match request
"""
from __future__ import annotations

import logging
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from users.models import PeerProfile
from users.permissions import IsActiveUser, IsClient, IsPeer

from matching.services.matching_engine import select_peer
from matching.models import MatchAttempt, MatchQueue, MatchSession, MatchStatus, MatchType
from matching.serializers import (
    FeedbackSerializer,
    MatchRequestSerializer,
    SessionListSerializer,
)

logger = logging.getLogger(__name__)

MATCH_TTL_SECONDS = 120   # peer has 2 minutes to accept before session expires


# ---------------------------------------------------------------------------
# Helper: send WebSocket notification (graceful no-op if channels not wired)
# ---------------------------------------------------------------------------

def _notify(group: str, payload: dict) -> None:
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer
        layer = get_channel_layer()
        if layer:
            async_to_sync(layer.group_send)(group, payload)
    except Exception as exc:
        logger.debug("WebSocket notify skipped (%s): %s", group, exc)


# ---------------------------------------------------------------------------
# 1. Request a match
# ---------------------------------------------------------------------------

class MatchView(APIView):
    """
    POST /api/matching/match/

    Client submits what they want to talk about.
    Returns session details + peer preview if a match is found.
    Queues the client if no peers are available.
    """
    permission_classes = [IsClient]

    def post(self, request: Request) -> Response:
        serializer = MatchRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        topic        = serializer.validated_data["topic"].lower().strip()
        match_type   = serializer.validated_data["match_type"]
        is_emergency = serializer.validated_data["is_emergency"]

        client_profile = request.user.client_profile

        # Guard: no duplicate active sessions
        active = MatchSession.objects.filter(
            client  = client_profile,
            status__in = [
                MatchStatus.MATCHING, MatchStatus.MATCHED,
                MatchStatus.ACCEPTED, MatchStatus.ACTIVE,
            ],
        ).first()

        if active:
            return Response(
                {
                    "error":      True,
                    "code":       "session_exists",
                    "detail":     "You already have an active match in progress.",
                    "session_id": str(active.id),
                    "status":     active.status,
                    "topic":      active.topic,
                    "match_type": active.match_type,
                    "queued_at":  active.created_at.isoformat(),
                    "expires_at": active.expires_at.isoformat(),
                },
                status=status.HTTP_409_CONFLICT,
            )

        # Determine match type from topic if not explicitly set
        if match_type == MatchType.STANDARD:
            vent_hints = {"vent", "anger", "frustration", "rage", "scream", "cry"}
            if topic in vent_hints:
                match_type = MatchType.VENT

        with transaction.atomic():
            # Create session in MATCHING state
            expires_at = timezone.now() + timedelta(seconds=MATCH_TTL_SECONDS)
            session = MatchSession.objects.create(
                client     = client_profile,
                topic      = topic,
                match_type = match_type,
                status     = MatchStatus.MATCHING,
                expires_at = expires_at,
            )

            # Run matching engine
            peer, confidence = select_peer(topic)

            attempt = MatchAttempt.objects.create(
                session = session,
                peer    = peer,
                status  = MatchAttempt.AttemptStatus.PENDING if peer else MatchAttempt.AttemptStatus.NO_PEERS,
            )

            if not peer:
                # No peer → add to queue
                priority = (
                    MatchQueue.Priority.EMERGENCY if is_emergency
                    else MatchQueue.Priority.NORMAL
                )
                MatchQueue.objects.update_or_create(
                    client   = client_profile,
                    defaults = {
                        "topic":      topic,
                        "priority":   priority,
                        "expires_at": expires_at,
                        "is_active":  True,
                    },
                )
                attempt.status = MatchAttempt.AttemptStatus.NO_PEERS
                attempt.save(update_fields=["status"])

                queue_position = MatchQueue.objects.filter(
                    is_active = True,
                    priority__gte = priority,
                ).count()

                return Response(
                    {
                        "error":                   True,
                        "code":                    "no_peers_available",
                        "detail":                  (
                            "No peers are available right now. "
                            "You have been added to the queue."
                        ),
                        "in_queue":                True,
                        "queue_position":          queue_position,
                        "estimated_wait_minutes":  3,
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            # Peer found — update session
            session.status           = MatchStatus.MATCHED
            session.match_confidence = confidence
            session.save(update_fields=["status", "match_confidence", "updated_at"])

            attempt.confidence_score = confidence
            attempt.status           = MatchAttempt.AttemptStatus.MATCHED
            attempt.resolved_at      = timezone.now()
            attempt.save(update_fields=["confidence_score", "status", "resolved_at"])

        # Notify peer (WebSocket — no-op if not connected)
        _notify(
            f"peer_{peer.user.id}",
            {
                "type":        "match_request",
                "session_id":  str(session.id),
                "client_name": client_profile.display_name or "Anonymous",
                "topic":       topic,
                "expires_in":  MATCH_TTL_SECONDS,
            },
        )

        return Response(
            {
                "session_id":         str(session.id),
                "peer_id":            str(peer.user.id),
                "peer_name":          peer.display_name or "Anonymous",
                "peer_rating":        float(peer.average_rating or 0),
                "peer_sessions":      peer.total_sessions,
                "experience_tags":    peer.get_experience_tags(),
                "confidence_score":   confidence,
                "expires_at":         session.expires_at.isoformat(),
                "expires_in_seconds": MATCH_TTL_SECONDS,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 2. Client queue view
# ---------------------------------------------------------------------------

class ClientQueueView(APIView):
    """
    GET /api/matching/client/queue/

    Returns the client's currently active/matching sessions
    so the frontend queue page can display them.
    """
    permission_classes = [IsClient]

    def get(self, request: Request) -> Response:
        client = request.user.client_profile

        active_sessions = MatchSession.objects.filter(
            client=client,
            status__in=[
                MatchStatus.MATCHING,
                MatchStatus.MATCHED,
                MatchStatus.ACCEPTED,
            ],
        ).order_by("-created_at")

        queued_matches = [
            {
                "id":                     str(session.id),
                "topic":                  session.topic,
                "match_type":             session.match_type,
                "queued_at":              session.created_at.isoformat(),
                "expires_at":             session.expires_at.isoformat(),
                "status":                 session.status,
                "estimated_wait_seconds": 180,
            }
            for session in active_sessions
        ]

        return Response({"queued_matches": queued_matches}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 3. Accept match
# ---------------------------------------------------------------------------

class AcceptMatchView(APIView):
    """
    POST /api/matching/sessions/<session_id>/accept/

    Peer accepts the pending match.
    """
    permission_classes = [IsPeer]

    def post(self, request: Request, session_id: str) -> Response:
        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id)
        except (MatchSession.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Session not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        peer_profile = request.user.peer_profile

        if session.peer and session.peer != peer_profile:
            return Response(
                {"error": True, "code": "wrong_peer", "detail": "This match is not for you."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if session.is_expired:
            session.expire()
            return Response(
                {"error": True, "code": "expired", "detail": "This match request has expired."},
                status=status.HTTP_410_GONE,
            )

        if session.status not in (MatchStatus.MATCHED, MatchStatus.MATCHING):
            return Response(
                {
                    "error":  True,
                    "code":   "wrong_status",
                    "detail": f"Cannot accept a session in '{session.status}' state.",
                },
                status=status.HTTP_409_CONFLICT,
            )

        with transaction.atomic():
            session.accept(peer_profile)

        ws_url = None
        try:
            from rooms.services import create_room_for_session, inject_system_message
            room = create_room_for_session(session)
            inject_system_message(
                room,
                f"{peer_profile.display_name or 'Your peer'} joined the session.",
            )
            ws_url = f"/ws/rooms/{session.room_id}/"
            logger.info(
                "AcceptMatchView: room %s created for session %s",
                room.room_id, session.id,
            )
        except Exception as exc:
            logger.warning(
                "AcceptMatchView: room creation failed for session %s: %s",
                session.id, exc,
            )

        _notify(
            f"client_{session.client.user.id}",
            {
                "type":       "match_accepted",
                "session_id": str(session.id),
                "peer_name":  peer_profile.display_name or "Anonymous",
                "room_id":    str(session.room_id),
                "ws_url":     ws_url,
            },
        )

        return Response(
            {
                "detail":      "Match accepted.",
                "session_id":  str(session.id),
                "room_id":     str(session.room_id),
                "ws_url":      ws_url,
                "client_name": session.client.display_name or "Anonymous",
                "topic":       session.topic,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 4. Session status poll
# ---------------------------------------------------------------------------

class SessionStatusView(APIView):
    """
    GET /api/matching/sessions/<session_id>/
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, session_id: str) -> Response:
        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id)
        except (MatchSession.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Session not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        is_client = (
            hasattr(request.user, "client_profile")
            and session.client.user == request.user
        )
        is_peer = (
            hasattr(request.user, "peer_profile")
            and session.peer
            and session.peer.user == request.user
        )

        if not (is_client or is_peer):
            return Response(
                {"error": True, "code": "forbidden", "detail": "Not part of this session."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if session.is_expired:
            session.expire()

        return Response(
            {
                "id":           str(session.id),
                "status":       session.status,
                "match_type":   session.match_type,
                "topic":        session.topic,
                "peer_name":    session.peer.display_name if session.peer else None,
                "client_name":  session.client.display_name or "Anonymous",
                "room_id":      str(session.room_id) if session.status in (
                                    MatchStatus.ACCEPTED, MatchStatus.ACTIVE
                                ) else None,
                "expires_at":   session.expires_at.isoformat(),
                "accepted_at":  session.accepted_at.isoformat() if session.accepted_at else None,
                "is_expired":   session.is_expired,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 5. Client session list
# ---------------------------------------------------------------------------

class ClientSessionListView(APIView):
    """
    GET /api/sessions/client/upcoming/
    """
    permission_classes = [IsClient]

    def get(self, request: Request) -> Response:
        client = request.user.client_profile

        upcoming = (
            MatchSession.objects
            .filter(
                client     = client,
                status__in = [MatchStatus.ACCEPTED, MatchStatus.ACTIVE],
            )
            .select_related("peer__user")
            .order_by("created_at")
        )

        past = (
            MatchSession.objects
            .filter(
                client     = client,
                status__in = [MatchStatus.COMPLETED, MatchStatus.CANCELLED, MatchStatus.EXPIRED],
            )
            .select_related("peer__user")
            .order_by("-created_at")[:50]
        )

        ctx = {"request": request}
        return Response(
            {
                "upcoming": SessionListSerializer(upcoming, many=True, context=ctx).data,
                "past":     SessionListSerializer(past,     many=True, context=ctx).data,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 6. Peer session list
# ---------------------------------------------------------------------------

class PeerSessionListView(APIView):
    """
    GET /api/sessions/peer/upcoming/
    """
    permission_classes = [IsPeer]

    def get(self, request: Request) -> Response:
        peer = request.user.peer_profile

        upcoming = (
            MatchSession.objects
            .filter(
                peer       = peer,
                status__in = [MatchStatus.ACCEPTED, MatchStatus.ACTIVE],
            )
            .select_related("client__user")
            .order_by("created_at")
        )

        past = (
            MatchSession.objects
            .filter(
                peer       = peer,
                status__in = [MatchStatus.COMPLETED, MatchStatus.CANCELLED],
            )
            .select_related("client__user")
            .order_by("-created_at")[:50]
        )

        ctx = {"request": request}
        return Response(
            {
                "upcoming": SessionListSerializer(upcoming, many=True, context=ctx).data,
                "past":     SessionListSerializer(past,     many=True, context=ctx).data,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 7. Join session
# ---------------------------------------------------------------------------

class JoinSessionView(APIView):
    """
    GET /api/sessions/<session_id>/join/
    """
    permission_classes = [IsActiveUser]

    def get(self, request: Request, session_id: str) -> Response:
        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id)
        except (MatchSession.DoesNotExist, ValueError):
            return Response(
                {"error": True, "code": "not_found", "detail": "Session not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        is_client = (
            hasattr(request.user, "client_profile")
            and session.client.user == request.user
        )
        is_peer = (
            hasattr(request.user, "peer_profile")
            and session.peer
            and session.peer.user == request.user
        )

        if not (is_client or is_peer):
            return Response(
                {"error": True, "code": "forbidden", "detail": "Not part of this session."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if session.status not in (MatchStatus.ACCEPTED, MatchStatus.ACTIVE):
            return Response(
                {
                    "error":  True,
                    "code":   "not_ready",
                    "detail": "Session is not yet ready to join.",
                    "status": session.status,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if session.status == MatchStatus.ACCEPTED:
            session.start()

        other_name = (
            (session.peer.display_name or "Anonymous") if is_client
            else (session.client.display_name or "Anonymous")
        )

        return Response(
            {
                "room_url":    f"/room/{session.room_id}",
                "room_id":     str(session.room_id),
                "session_id":  str(session.id),
                "other_name":  other_name,
                "topic":       session.topic,
            },
            status=status.HTTP_200_OK,
        )


# ---------------------------------------------------------------------------
# 8. Submit feedback
# ---------------------------------------------------------------------------

class SessionFeedbackView(APIView):
    """
    POST /api/sessions/<session_id>/feedback/
    """
    permission_classes = [IsActiveUser]

    def post(self, request: Request, session_id: str) -> Response:
        try:
            session = MatchSession.objects.select_related(
                "client__user", "peer__user"
            ).get(id=session_id, status=MatchStatus.COMPLETED)
        except (MatchSession.DoesNotExist, ValueError):
            return Response(
                {
                    "error":  True,
                    "code":   "not_found",
                    "detail": "Completed session not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        ser = FeedbackSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        rating   = ser.validated_data["rating"]
        feedback = ser.validated_data["feedback"]

        is_client = (
            hasattr(request.user, "client_profile")
            and session.client.user == request.user
        )
        is_peer = (
            hasattr(request.user, "peer_profile")
            and session.peer
            and session.peer.user == request.user
        )

        if not (is_client or is_peer):
            return Response(
                {"error": True, "code": "forbidden", "detail": "Not part of this session."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if is_client:
            if session.client_rating is not None:
                return Response(
                    {"error": True, "code": "already_given", "detail": "Feedback already submitted."},
                    status=status.HTTP_409_CONFLICT,
                )
            session.client_rating   = rating
            session.client_feedback = feedback
            session.save(update_fields=["client_rating", "client_feedback", "updated_at"])

            if session.peer:
                peer  = session.peer
                total = peer.total_ratings + 1
                new_avg = (float(peer.average_rating or 0) * peer.total_ratings + rating) / total
                peer.average_rating = round(new_avg, 2)
                peer.total_ratings  = total
                peer.save(update_fields=["average_rating", "total_ratings"])

        else:
            if session.peer_rating is not None:
                return Response(
                    {"error": True, "code": "already_given", "detail": "Feedback already submitted."},
                    status=status.HTTP_409_CONFLICT,
                )
            session.peer_rating   = rating
            session.peer_feedback = feedback
            session.save(update_fields=["peer_rating", "peer_feedback", "updated_at"])

        return Response({"detail": "Feedback submitted. Thank you."}, status=status.HTTP_200_OK)


# ---------------------------------------------------------------------------
# 9. Cancel session (client)
# ---------------------------------------------------------------------------

class CancelSessionView(APIView):
    """
    POST /api/matching/sessions/<session_id>/cancel/

    Client cancels a match request that hasn't been accepted yet.
    """
    permission_classes = [IsClient]

    def post(self, request: Request, session_id: str) -> Response:
        try:
            session = MatchSession.objects.get(id=session_id)
        except (MatchSession.DoesNotExist, ValueError):
            return Response({"detail": "Session not found"}, status=404)

        if session.client.user != request.user:
            return Response({"detail": "Not your session"}, status=403)

        if session.status in (MatchStatus.ACCEPTED, MatchStatus.ACTIVE):
            return Response({"detail": "Cannot cancel an active session"}, status=400)

        session.status = MatchStatus.CANCELLED
        session.save(update_fields=["status", "updated_at"])
        return Response({"detail": "Cancelled"}, status=200)