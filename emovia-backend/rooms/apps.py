from django.apps import AppConfig


class RoomsConfig(AppConfig):
    name               = "rooms"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        # Import signals if any are added in future
        pass