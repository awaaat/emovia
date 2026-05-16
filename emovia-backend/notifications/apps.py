"""
notifications/apps.py
"""
from django.apps import AppConfig


class NotificationsConfig(AppConfig):
    name               = "notifications"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Celery Beat schedule is wired in core/celery.py.
        # Signal hooks would be imported here if added in future.
        pass