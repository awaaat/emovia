"""
rooms/services/room_service.py

Business logic for room lifecycle management.

Called by:
  - matching/views.py  (AcceptMatchView) → create_room_for_session()
  - rooms/views.py     (RoomCloseView)   → handled inline but service
                                           available for background tasks
  - Celery tasks (future)                → expire_stale_rooms()

Decoupled from the views so the logic can be tested without HTTP context.
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


def create_room_for_session(session) -> "rooms.models.Room":
    """
    Create (or get) the Room record for a MatchSession after the peer accepts.

    Called by matching.views.AcceptMatchView immediately after
    session.accept(peer_profile) so that the room exists before the
    WebSocket URL is sent to both participants.

    Idempotent — safe to call multiple times; returns existing room if found.

    Parameters
    ----------
    session : matching.models.MatchSession
        The just-accepted session.  Must have .room_id, .client, .peer set.

    Returns
    -------
    rooms.models.Room
    """
    from rooms.models import Room, RoomStatus

    with transaction.atomic():
        room, created = Room.objects.get_or_create(
            room_id  = session.room_id,
            defaults = {
                "client": session.client.user,
                "peer":   session.peer.user,
                "status": RoomStatus.PENDING,
            },
        )

    if created:
        logger.info(
            "create_room_for_session: Room %s created for session %s",
            room.room_id, session.id,
        )
    else:
        logger.debug(
            "create_room_for_session: Room %s already existed for session %s",
            room.room_id, session.id,
        )

    return room


def inject_system_message(room, content: str) -> "rooms.models.Message":
    """
    Insert a server-generated system message into the room.

    Examples: "Peer joined the session", "Session ended", "Recording paused".
    System messages have sender=None and message_type='system'.
    They are broadcast over WebSocket by the calling code.
    """
    from rooms.models import Message, MessageType

    msg = Message.objects.create(
        room         = room,
        sender       = None,
        message_type = MessageType.SYSTEM,
        content      = content,
    )
    logger.debug("inject_system_message: '%s' in room %s", content, room.room_id)
    return msg


def expire_stale_rooms() -> int:
    """
    Close rooms whose underlying MatchSession has expired/cancelled but
    whose Room.status is still open.

    Intended to be called from a periodic Celery task.

    Returns the number of rooms closed.
    """
    from rooms.models import Room, RoomStatus
    from matching.models import MatchSession, MatchStatus

    expired_room_ids = (
        MatchSession.objects
        .filter(
            status__in = [MatchStatus.EXPIRED, MatchStatus.CANCELLED],
            room_id__isnull = False,
        )
        .values_list("room_id", flat=True)
    )

    stale_rooms = Room.objects.filter(
        room_id__in = expired_room_ids,
        status__in  = [RoomStatus.PENDING, RoomStatus.ACTIVE, RoomStatus.IDLE],
    )

    count = 0
    for room in stale_rooms:
        duration = 0
        if room.opened_at:
            duration = int((timezone.now() - room.opened_at).total_seconds())
        room.close(duration_seconds=duration)

        # Notify any lingering WebSocket clients
        try:
            from asgiref.sync import async_to_sync
            from channels.layers import get_channel_layer
            layer = get_channel_layer()
            if layer:
                async_to_sync(layer.group_send)(
                    f"room_{room.room_id}",
                    {"type": "room.closed", "reason": "Session expired."},
                )
        except Exception as exc:
            logger.debug("expire_stale_rooms: WS notify failed for %s: %s", room.room_id, exc)

        count += 1

    if count:
        logger.info("expire_stale_rooms: closed %d stale room(s).", count)

    return count