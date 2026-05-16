"""
rooms/routing.py

Django Channels WebSocket URL routing for the rooms app.

Registered in core/asgi.py via:
  from rooms.routing import websocket_urlpatterns

WebSocket URL:
  ws(s)://host/ws/rooms/<room_id>/?token=<jwt_access_token>

room_id must match the MatchSession.room_id (UUID).
"""
from django.urls import re_path

from rooms.consumers import ChatConsumer

websocket_urlpatterns = [
    re_path(
        r"^ws/rooms/(?P<room_id>[0-9a-f-]{36})/$",
        ChatConsumer.as_asgi(),
    ),
]