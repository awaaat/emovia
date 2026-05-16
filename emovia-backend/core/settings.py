"""
core/settings.py

Django settings for the Emovia platform.

Environment variables  (set via .env / docker / hosting platform secrets)
-------------------------------------------------------------------------
SECRET_KEY                      — required in production
DATABASE_URL                    — optional, defaults to SQLite for local dev
REDIS_URL                       — optional, defaults to redis://localhost:6379/0
DEFAULT_FROM_EMAIL              — "Emovia <noreply@emovia.io>"
FRONTEND_BASE_URL               — "https://app.emovia.io"   (no trailing slash)
BACKEND_BASE_URL                — "https://api.emovia.io"   (no trailing slash)
PEER_APPLICATIONS_EMAIL         — "peers@emovia.io"
EMAIL_HOST / EMAIL_PORT / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD
CURRENT_TERMS_VERSION           — e.g. "2024-01"  (bump to trigger re-consent)
CURRENT_PRIVACY_VERSION         — e.g. "2024-01"
CURRENT_CODE_OF_CONDUCT_VERSION — e.g. "2024-01"
"""
from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Load .env
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------

SECRET_KEY = os.environ.get(
    "SECRET_KEY",
    # Insecure fallback for local dev ONLY — never deploy without overriding.
    "django-insecure-k7mo3+kssbqz5$q=ws1=4zv1dh^s^)*5sw%-s74735x5$3q4%j",
)

DEBUG = os.environ.get("DEBUG", "True") == "True"

ALLOWED_HOSTS = os.environ.get("ALLOWED_HOSTS", "localhost 127.0.0.1").split()

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]


# ---------------------------------------------------------------------------
# Custom platform settings
# ---------------------------------------------------------------------------

FRONTEND_BASE_URL       = os.environ.get("FRONTEND_BASE_URL", "http://localhost:3000")
BACKEND_BASE_URL        = os.environ.get("BACKEND_BASE_URL",  "http://localhost:8000")
PEER_APPLICATIONS_EMAIL = os.environ.get("PEER_APPLICATIONS_EMAIL", "peers@emovia.io")

# Consent versioning — bump these values when ToS / Privacy / CoC change.
CURRENT_TERMS_VERSION           = os.environ.get("CURRENT_TERMS_VERSION",           "")
CURRENT_PRIVACY_VERSION         = os.environ.get("CURRENT_PRIVACY_VERSION",         "")
CURRENT_CODE_OF_CONDUCT_VERSION = os.environ.get("CURRENT_CODE_OF_CONDUCT_VERSION", "")


# ---------------------------------------------------------------------------
# Application definition
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    # Django core
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    # Third-party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "channels",

    # Emovia apps
    "users.apps.UsersConfig",
    "ai",
    "analytics",
    "gamification",
    "journal",
    "licensing",
    "matching",
    "moderation",
    "notifications",
    "organizations",
    "payments",
    "resources",
    "rooms",
    "triage.apps.TriageConfig",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "core.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "core.wsgi.application"
ASGI_APPLICATION = "core.asgi.application"


# ---------------------------------------------------------------------------
# CORS
# ---------------------------------------------------------------------------

CORS_ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CORS_ALLOWED_ORIGINS", FRONTEND_BASE_URL).split(",")
    if origin.strip()
]


# ---------------------------------------------------------------------------
# Channels (Redis)
# ---------------------------------------------------------------------------

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [REDIS_URL],
        },
    },
}


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

AUTH_USER_MODEL = "users.User"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

DATABASES = {
    "default": dj_database_url.config(
        default=os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
        conn_max_age=None,  # persistent connections, never timeout
        conn_health_checks=True,
    )
}

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------

LANGUAGE_CODE = "en-us"
TIME_ZONE     = "UTC"
USE_I18N      = True
USE_TZ        = True


# ---------------------------------------------------------------------------
# Static and media files
# ---------------------------------------------------------------------------

STATIC_URL  = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL  = "media/"
MEDIA_ROOT = BASE_DIR / "media"


# ---------------------------------------------------------------------------
# Default primary key
# ---------------------------------------------------------------------------

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
    ],
    "EXCEPTION_HANDLER": "core.exceptions.custom_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "300/minute",
        "login":               "5/minute",
        "password_reset":      "3/minute",
        "resend_verification": "3/minute",
    },
}


# ---------------------------------------------------------------------------
# Simple JWT
# ---------------------------------------------------------------------------

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME":  timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS":    True,
    "BLACKLIST_AFTER_ROTATION": True,
    "ALGORITHM":     "HS256",
    "SIGNING_KEY":   SECRET_KEY,
    "VERIFYING_KEY": None,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD":    "id",
    "USER_ID_CLAIM":    "user_id",
    "TOKEN_TYPE_CLAIM": "token_type",
}


# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------

CELERY_BROKER_URL          = os.environ.get("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND      = os.environ.get("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_ACCEPT_CONTENT      = ["json"]
CELERY_TASK_SERIALIZER     = "json"
CELERY_RESULT_SERIALIZER   = "json"
CELERY_TIMEZONE            = "UTC"
CELERY_TASK_ALWAYS_EAGER   = DEBUG  # run tasks synchronously in dev
CELERY_TASK_EAGER_PROPAGATES = True

# Celery Beat schedule — periodic tasks
from celery.schedules import crontab

CELERY_BEAT_SCHEDULE = {
    # Triage: daily wellbeing check for all active users
    "daily_wellbeing_check": {
        "task": "triage.tasks.daily_wellbeing_check",
        "schedule": crontab(hour=2, minute=0),
    },
    # Triage: send reminders for overdue follow‑up tasks every 15 minutes
    "send_follow_up_reminders": {
        "task": "triage.tasks.send_follow_up_reminders",
        "schedule": crontab(minute="*/15"),
    },
    # Triage: cleanup old safety checks weekly
    "cleanup_old_safety_checks": {
        "task": "triage.tasks.cleanup_old_safety_checks",
        "schedule": crontab(hour=3, minute=0, day_of_week=1),  # Monday 3am
    },
}


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------

EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend",
)

EMAIL_HOST          = os.environ.get("EMAIL_HOST",          "smtp.mailgun.org")
EMAIL_PORT          = int(os.environ.get("EMAIL_PORT",       "587"))
EMAIL_USE_TLS       = os.environ.get("EMAIL_USE_TLS",       "True") == "True"
EMAIL_HOST_USER     = os.environ.get("EMAIL_HOST_USER",     "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
DEFAULT_FROM_EMAIL  = os.environ.get("DEFAULT_FROM_EMAIL",  "Emovia <noreply@emovia.io>")


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{levelname} {asctime} {module} {process:d} {thread:d} {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class":     "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level":    os.environ.get("LOG_LEVEL", "INFO"),
    },
    "loggers": {
        "django": {
            "handlers":  ["console"],
            "level":     "WARNING",
            "propagate": False,
        },
        "users": {
            "handlers":  ["console"],
            "level":     "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
        "triage": {
            "handlers":  ["console"],
            "level":     "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
    },
}