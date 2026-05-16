"""
core/celery.py

Celery application configuration for the Emovia platform.

Workers:
  celery -A core worker -l INFO

Beat scheduler:
  celery -A core beat -l INFO --scheduler django_celery_beat.schedulers:DatabaseScheduler

Or run both together (dev only):
  celery -A core worker --beat -l INFO

Required packages (add to requirements.txt):
  celery>=5.3
  django-celery-beat>=2.5
  redis>=5.0            ← broker + result backend
"""
import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

app = Celery("emovia")

# Namespace CELERY_ means all Celery config keys in settings.py are prefixed.
# e.g. CELERY_BROKER_URL, CELERY_RESULT_BACKEND, etc.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Discover tasks in all INSTALLED_APPS
app.autodiscover_tasks()


# ---------------------------------------------------------------------------
# Beat schedule — periodic tasks
# ---------------------------------------------------------------------------

app.conf.beat_schedule = {
    # ── Notifications ─────────────────────────────────────────────────────
    # Sweep PENDING deliveries that are past their scheduled_for / quiet window.
    "deliver-pending-notifications": {
        "task":     "notifications.deliver_pending_notifications",
        "schedule": 300,   # every 5 minutes
        "options":  {"expires": 280},
    },
    # Daily digest for users with unread messages who haven't logged in recently.
    "send-unread-messages-digest": {
        "task":     "notifications.send_unread_messages_digest",
        "schedule": crontab(hour=9, minute=0),   # 09:00 UTC daily
        "options":  {"expires": 3600},
    },
    # Housekeeping: expire PENDING deliveries older than 24h.
    "expire-stale-pending-deliveries": {
        "task":     "notifications.expire_stale_pending_deliveries",
        "schedule": crontab(minute=0),   # hourly
        "options":  {"expires": 3500},
    },

    # ── Rooms ─────────────────────────────────────────────────────────────
    # Close rooms whose MatchSession has expired/cancelled.
    "expire-stale-rooms": {
        "task":     "notifications.rooms_expire_stale",   # see rooms_tasks.py stub below
        "schedule": crontab(minute="*/15"),               # every 15 minutes
        "options":  {"expires": 800},
    },
}

app.conf.beat_scheduler = "django_celery_beat.schedulers:DatabaseScheduler"

# Serialisation
app.conf.task_serializer   = "json"
app.conf.result_serializer = "json"
app.conf.accept_content    = ["json"]
app.conf.timezone          = "UTC"
app.conf.enable_utc        = True

# Result backend (tracks task state — useful for monitoring, not required for delivery)
# Set CELERY_RESULT_BACKEND in settings.py / .env
# e.g. CELERY_RESULT_BACKEND = "redis://localhost:6379/1"

# Retry policy defaults
app.conf.task_acks_late          = True
app.conf.task_reject_on_worker_lost = True
app.conf.worker_prefetch_multiplier = 1   # fair dispatch across workers


@app.task(bind=True)
def debug_task(self):
    print(f"Request: {self.request!r}")