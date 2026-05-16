"""
notifications/routing.py

WebSocket URL routing for the notifications app.
Mounted in core/asgi.py alongside rooms/routing.py.

WebSocket URL:
  ws(s)://host/ws/notifications/?token=<jwt_access_token>
"""
from django.urls import re_path
from notifications.consumers.notification_consumer import NotificationConsumer

websocket_urlpatterns = [
    re_path(r"^ws/notifications/$", NotificationConsumer.as_asgi()),
]