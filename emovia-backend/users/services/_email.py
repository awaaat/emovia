"""
users/services/_email.py

Internal email helper shared across service modules.
Not part of the public services API — import only within services/.
"""
from __future__ import annotations

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)


def send_email(subject: str, template: str, context: dict, to: str) -> None:
    """
    Render an HTML template, derive a plain-text fallback, dispatch.
    Logs and swallows SMTP errors — email failure must never break
    a registration or auth response. Users can always request a resend.
    """
    try:
        html_body  = render_to_string(template, context)
        plain_body = strip_tags(html_body)
        send_mail(
            subject        = subject,
            message        = plain_body,
            from_email     = settings.DEFAULT_FROM_EMAIL,
            recipient_list = [to],
            html_message   = html_body,
            fail_silently  = False,
        )
    except Exception:
        logger.exception("Email dispatch failed — template=%s to=%s", template, to)