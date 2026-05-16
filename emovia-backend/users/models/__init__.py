"""
users/models/__init__.py

Re-exports every public symbol from the users model sub-modules so that
the rest of the codebase can do:

    from users.models import User, ClientProfile, PeerProfile, UserRole, …

without knowing the internal file layout.
"""
from users.models.base import User, UserRole, UserManager
from users.models.client import ClientProfile, AnonymityLevel
from users.models.peer import PeerProfile, PeerStatus, AvailabilitySlot

__all__ = [
    # Base
    "User",
    "UserRole",
    "UserManager",
    # Client
    "ClientProfile",
    "AnonymityLevel",
    # Peer
    "PeerProfile",
    "PeerStatus",
    "AvailabilitySlot",
]