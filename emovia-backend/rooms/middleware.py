"""
rooms/middleware.py

JWT authentication middleware for Django Channels WebSocket connections.

Django's standard SessionAuthentication doesn't work over WebSockets because
the browser's WebSocket API doesn't allow setting Authorization headers.
The client must pass the JWT access token as a query parameter:

  ws://host/ws/rooms/<room_id>/?token=<access_token>

Security notes
--------------
  - Tokens in query params can appear in server logs.  Use TLS in production
    so the URL is encrypted in transit.
  - The token is validated once at connection time.  Subsequent messages on
    the same connection are trusted as that user.
  - Expired/invalid tokens result in scope["user"] being AnonymousUser,
    which the consumer rejects with close code 4001.
  - This middleware is applied ONLY to the WebSocket URL pattern; HTTP
    views continue to use DRF's JWTAuthentication header-based approach.
"""
from __future__ import annotations

from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _get_user_from_token(token_key: str):
    """
    Validate the JWT access token and return the corresponding User.
    Returns AnonymousUser on any failure.
    """
    from django.contrib.auth import get_user_model
    from rest_framework_simplejwt.tokens import AccessToken
    from rest_framework_simplejwt.exceptions import TokenError

    User = get_user_model()

    try:
        token   = AccessToken(token_key)
        user_id = token.get("user_id")
        if not user_id:
            return AnonymousUser()
        user = User.objects.get(
            pk                 = user_id,
            is_active          = True,
            deleted_at__isnull = True,
        )
        return user
    except (TokenError, User.DoesNotExist, Exception):
        return AnonymousUser()


class JWTAuthMiddleware(BaseMiddleware):
    """
    Channels middleware that reads ?token=<jwt> from the WebSocket URL and
    populates scope["user"] before the consumer's connect() is called.

    Usage in asgi.py / routing.py:
        application = JWTAuthMiddleware(URLRouter(websocket_urlpatterns))
    """

    async def __call__(self, scope, receive, send):
        # Only process WebSocket connections
        if scope["type"] == "websocket":
            query_string = scope.get("query_string", b"").decode()
            params       = parse_qs(query_string)
            token_list   = params.get("token", [])

            if token_list:
                scope["user"] = await _get_user_from_token(token_list[0])
            else:
                scope["user"] = AnonymousUser()

        await super().__call__(scope, receive, send)