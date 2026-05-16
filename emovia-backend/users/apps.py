"""
users/apps.py

AppConfig for the users app.
The ready() hook imports signals so the post_save receiver that
auto-creates role profiles is connected before any request is handled.
"""
from django.apps import AppConfig


class UsersConfig(AppConfig):
    name              = "users"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        import users.signals  # noqa: F401  — connects create_role_profile receiver