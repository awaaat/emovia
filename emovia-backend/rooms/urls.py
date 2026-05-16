"""
rooms/urls.py

REST URL patterns for the rooms app.

WebSocket URL patterns are in rooms/routing.py (consumed by asgi.py).

REST endpoints (mounted at /api/rooms/ in core/urls.py):
  GET  /api/rooms/<room_id>/                   — room detail
  GET  /api/rooms/<room_id>/messages/          — paginated message history
  POST /api/rooms/<room_id>/messages/media/    — upload media attachment
  POST /api/rooms/<room_id>/close/             — close room
  GET  /api/rooms/<room_id>/calls/             — list calls
  GET  /api/rooms/<room_id>/calls/<call_id>/   — call detail (for WS reconnect)
  GET  /api/rooms/<room_id>/unread/            — unread count badge
"""
from django.urls import path

from rooms.views import (
    RoomDetailView,
    MessageHistoryView,
    MediaUploadView,
    RoomCloseView,
    CallListView,
    CallDetailView,
    UnreadCountView,
)

app_name = "rooms"

urlpatterns = [
    path("<uuid:room_id>/",                          RoomDetailView.as_view(),    name="room-detail"),
    path("<uuid:room_id>/messages/",                 MessageHistoryView.as_view(), name="message-history"),
    path("<uuid:room_id>/messages/media/",           MediaUploadView.as_view(),   name="media-upload"),
    path("<uuid:room_id>/close/",                    RoomCloseView.as_view(),     name="room-close"),
    path("<uuid:room_id>/calls/",                    CallListView.as_view(),      name="call-list"),
    path("<uuid:room_id>/calls/<uuid:call_id>/",     CallDetailView.as_view(),    name="call-detail"),
    path("<uuid:room_id>/unread/",                   UnreadCountView.as_view(),   name="unread-count"),
]