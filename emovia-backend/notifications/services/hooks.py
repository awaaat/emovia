"""
notifications/services/hooks.py

Platform notification hooks.

This file documents EVERY callsite where notification events must fire,
and provides the exact code to add to each existing file.

All notification calls are:
  - Non-blocking  (email/push is Celery async)
  - Non-fatal     (wrapped in try/except in events.py)
  - Idempotent    (safe to call once per event)

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
CALLSITE SUMMARY
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

FILE                              EVENT                   FUNCTION
──────────────────────────────────────────────────────────────
matching/views.py  MatchView      match found             on_match_found
matching/views.py  MatchView      no peers / queued       on_match_queued
matching/views.py  AcceptMatchView match accepted         on_match_accepted
matching/views.py  SessionStatusView  auto-expire         on_match_expired
rooms/views.py     RoomCloseView   session completed      on_session_completed
rooms/consumers/   ChatConsumer    new message            on_new_message
rooms/consumers/   ChatConsumer    call incoming          on_call_incoming
rooms/consumers/   ChatConsumer    call missed            on_call_missed
rooms/views.py     JoinSessionView session starting       on_session_starting
users/views/       registration    application received   on_application_received
users/views/       peer pipeline   vetting update         on_vetting_update

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

# =============================================================================
# PATCH 1 — matching/views.py :: MatchView.post()
# =============================================================================
#
# After the `_notify(f"peer_{peer.user.id}", {...})` call at the end of MatchView,
# add:
#
#     try:
#         from notifications.services import on_match_found
#         on_match_found(session)
#     except Exception:
#         pass
#
# And inside the `if not peer:` block, after MatchQueue.objects.update_or_create,
# add:
#
#     try:
#         from notifications.services import on_match_queued
#         on_match_queued(session, queue_position=queue_position)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 2 — matching/views.py :: AcceptMatchView.post()
# =============================================================================
#
# After the existing `_notify(f"client_{session.client.user.id}", {...})` call,
# add:
#
#     try:
#         from notifications.services import on_match_accepted
#         on_match_accepted(session)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 3 — matching/views.py :: SessionStatusView.get()
# =============================================================================
#
# Inside the `if session.is_expired:` block, after session.expire(), add:
#
#     try:
#         from notifications.services import on_match_expired
#         on_match_expired(session)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 4 — rooms/views.py :: RoomCloseView.post()
# =============================================================================
#
# After `room.close(duration_seconds=duration)` inside the atomic block, add:
#
#     try:
#         from notifications.services import on_session_completed
#         from matching.models import MatchSession
#         session = MatchSession.objects.get(room_id=room.room_id)
#         on_session_completed(session)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 5 — rooms/consumers/chat_consumer.py :: _handle_chat_message
# =============================================================================
#
# After the `await self.channel_layer.group_send(self.group_name, {...})` fan-out,
# add:
#
#     # Notify offline recipient via push/email
#     try:
#         from asgiref.sync import sync_to_async
#         from notifications.services import on_new_message
#         await sync_to_async(on_new_message)(msg, self.room)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 6 — rooms/consumers/chat_consumer.py :: _handle_call_initiate
# =============================================================================
#
# After `await self.channel_layer.group_send(self.group_name, {"type": "call.incoming", ...})`
# add:
#
#     try:
#         from asgiref.sync import sync_to_async
#         from notifications.services import on_call_incoming
#         await sync_to_async(on_call_incoming)(call, self.room)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 7 — rooms/consumers/chat_consumer.py :: _handle_call_end
# =============================================================================
#
# After `await self._end_call(call)`, add:
#
#     try:
#         from asgiref.sync import sync_to_async
#         from notifications.services import on_call_missed
#         from rooms.models import CallStatus
#         call_obj = await self._get_call(call_id)
#         if call_obj and call_obj.status == CallStatus.MISSED:
#             await sync_to_async(on_call_missed)(call_obj, self.room)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 8 — matching/views.py :: JoinSessionView.get()
# =============================================================================
#
# After `session.start()`, add:
#
#     try:
#         from notifications.services import on_session_starting
#         on_session_starting(session)
#     except Exception:
#         pass
#
# =============================================================================
# PATCH 9 — users/views/registration.py :: PeerApplicationView.post()
# =============================================================================
#
# After `payload = PeerApplicationService.register(serializer)`, add:
#
#     try:
#         from django.contrib.auth import get_user_model
#         from notifications.services import on_application_received
#         User = get_user_model()
#         user = User.objects.get(email=serializer.validated_data["email"])
#         on_application_received(user, user.peer_profile)
#     except Exception:
#         pass
#
# =============================================================================