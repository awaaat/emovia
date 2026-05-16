"""
core/asgi.py

ASGI config for the Emovia platform.

Supports both HTTP (Django) and WebSocket (Django Channels):
  ws(s)://host/ws/rooms/<room_id>/?token=<jwt>          — chat rooms
  ws(s)://host/ws/notifications/?token=<jwt>            — personal notifications

Authentication:
  JWTAuthMiddleware reads ?token=<jwt> from the query string.
  Unauthenticated connections are closed with code 4001 by the consumer.
"""
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

# Must be initialised before importing Channels or apps.
django_asgi_app = get_asgi_application()

from channels.routing import ProtocolTypeRouter, URLRouter  # noqa: E402

from rooms.middleware import JWTAuthMiddleware                       # noqa: E402
from rooms.routing import websocket_urlpatterns as room_ws_patterns  # noqa: E402
from notifications.routing import websocket_urlpatterns as notification_ws_patterns  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    "websocket": JWTAuthMiddleware(
        URLRouter(
            room_ws_patterns + notification_ws_patterns
        )
    ),
})