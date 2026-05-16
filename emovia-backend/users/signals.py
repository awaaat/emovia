"""
users/signals.py

Signal receivers for the users app.

Profile auto-creation
---------------------
Whenever a new User is saved (created=True), we create the matching
role-specific profile record.  This keeps serializer `create()` methods
clean — they call `user.peer_profile` / `user.client_profile` immediately
after `User.objects.create_user(...)` and the profile is already there.

We use `get_or_create` rather than `create` to be idempotent — safe
to call in tests, migrations, and management commands without explosions.
"""
from __future__ import annotations

import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

from users.models import User, UserRole, ClientProfile, PeerProfile

logger = logging.getLogger(__name__)


@receiver(post_save, sender=User)
def create_role_profile(sender, instance: User, created: bool, **kwargs) -> None:
    """
    Create the appropriate profile on first save.
    Runs inside the same transaction as the User save.
    """
    if not created:
        return

    if instance.role == UserRole.CLIENT:
        profile, was_created = ClientProfile.objects.get_or_create(user=instance)
        if was_created:
            logger.debug("ClientProfile created for user %s", instance.pk)

    elif instance.role == UserRole.PEER:
        profile, was_created = PeerProfile.objects.get_or_create(user=instance)
        if was_created:
            logger.debug("PeerProfile created for user %s", instance.pk)