"""
journal/services/ai_service.py

AI reflection generation service for journal entries.

Architecture
------------
This service is called ONLY from the Celery task `generate_ai_reflection_task`.
It is never called inline from views — AI calls are always async.

The reflection is a short, supportive, non-clinical paragraph that:
  - Acknowledges the feelings expressed in the entry.
  - Does NOT diagnose or prescribe.
  - Does NOT reproduce the client's words verbatim (privacy).
  - Ends with a gentle, open-ended reflection question.
  - Stays under 200 words.

Safety guardrails
-----------------
  - Content is filtered through a safety check before storage.
  - If the entry contains crisis signals (suicidal ideation, self-harm),
    the reflection is replaced with a crisis resource signpost and the
    moderation team is alerted.
  - The generated text is never shown until the task completes successfully.
  - If the AI call fails, ai_reflection_requested is reset so the client
    can retry.

This module uses the Anthropic Claude API directly (via the Python SDK
or HTTP). Configure ANTHROPIC_API_KEY in settings / .env.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Crisis detection heuristics
# ---------------------------------------------------------------------------

_CRISIS_SIGNALS = frozenset([
    "kill myself", "killing myself", "end my life", "want to die",
    "suicide", "suicidal", "self-harm", "self harm", "cut myself",
    "hurt myself", "no reason to live", "can't go on", "cannot go on",
    "don't want to be here", "not worth living",
])


def _contains_crisis_signal(text: str) -> bool:
    lower = text.lower()
    return any(signal in lower for signal in _CRISIS_SIGNALS)


# ---------------------------------------------------------------------------
# Prompt builder
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """
You are a compassionate, non-clinical journalling assistant on a mental health
peer support platform. Your role is to write a short, warm, supportive reflection
in response to a journal entry.

Rules you must always follow:
1. Write in second person ("You seem to...", "It sounds like...").
2. Acknowledge the emotions expressed — never minimise or dismiss them.
3. Do NOT diagnose, prescribe medication, or make clinical assessments.
4. Do NOT reproduce the user's words verbatim — paraphrase in your own warm voice.
5. Do NOT give specific advice unless asked.
6. End with a single gentle, open-ended reflection question (not multiple questions).
7. Stay under 200 words.
8. If the entry expresses crisis-level distress (suicidal ideation, self-harm),
   respond ONLY with:
   "CRISIS_DETECTED" (exactly this string, nothing else).
9. Never break character or reveal that you are an AI.
10. Your tone is warm, human, and grounded — not cheerful or dismissive.
""".strip()


def _build_user_prompt(entry_body: str, title: str = "") -> str:
    heading = f"Title: {title}\n\n" if title else ""
    return (
        f"Journal entry:\n{heading}{entry_body}\n\n"
        "Please write a supportive reflection for this journal entry."
    )


# ---------------------------------------------------------------------------
# AI call
# ---------------------------------------------------------------------------

def generate_reflection(entry_body: str, title: str = "") -> Optional[str]:
    """
    Call the Anthropic API and return the reflection text.

    Returns None on failure (caller handles retry/reset logic).
    Returns the string "CRISIS_DETECTED" if the model flags a crisis.
    """
    api_key = getattr(settings, "ANTHROPIC_API_KEY", "") or os.environ.get("ANTHROPIC_API_KEY", "")

    if not api_key:
        logger.error("generate_reflection: ANTHROPIC_API_KEY is not configured.")
        return None

    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)
        message = client.messages.create(
            model      = "claude-opus-4-6",
            max_tokens = 400,
            system     = _SYSTEM_PROMPT,
            messages   = [
                {
                    "role":    "user",
                    "content": _build_user_prompt(entry_body, title),
                }
            ],
        )
        text = message.content[0].text.strip() if message.content else ""
        return text if text else None

    except ImportError:
        # Fallback: HTTP call without the SDK
        return _generate_reflection_http(api_key, entry_body, title)

    except Exception as exc:
        logger.exception("generate_reflection: API call failed: %s", exc)
        return None


def _generate_reflection_http(api_key: str, entry_body: str, title: str) -> Optional[str]:
    """HTTP fallback when the anthropic SDK is not installed."""
    import json
    import urllib.request
    import urllib.error

    payload = json.dumps({
        "model":      "claude-opus-4-6",
        "max_tokens": 400,
        "system":     _SYSTEM_PROMPT,
        "messages":   [
            {
                "role":    "user",
                "content": _build_user_prompt(entry_body, title),
            }
        ],
    }).encode()

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data    = payload,
        headers = {
            "Content-Type":    "application/json",
            "x-api-key":       api_key,
            "anthropic-version": "2023-06-01",
        },
        method = "POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read())
            return data.get("content", [{}])[0].get("text", "").strip() or None
    except Exception as exc:
        logger.exception("_generate_reflection_http: HTTP call failed: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Main entry point (called by Celery task)
# ---------------------------------------------------------------------------

def process_ai_reflection(entry_id: str) -> None:
    """
    Generate and store an AI reflection for the given JournalEntry.

    Flow:
      1. Load the entry.
      2. Re-check that reflection is still requested and entry is not deleted.
      3. Check for crisis signals in the entry body.
         a. If crisis detected by heuristics → signpost immediately; alert moderation.
      4. Call the AI.
      5. If AI returns CRISIS_DETECTED → signpost; alert moderation.
      6. Store reflection on the entry.
      7. Reset ai_reflection_requested on failure.

    Called by: journal.tasks.generate_ai_reflection_task
    """
    from journal.models import JournalEntry

    try:
        entry = JournalEntry.objects.get(id=entry_id)
    except JournalEntry.DoesNotExist:
        logger.warning("process_ai_reflection: entry %s not found.", entry_id)
        return

    # Guard: not deleted, still requested
    if entry.is_deleted:
        logger.debug("process_ai_reflection: entry %s is deleted — skip.", entry_id)
        return

    if not entry.ai_reflection_requested:
        logger.debug("process_ai_reflection: entry %s no longer requested — skip.", entry_id)
        return

    # Safety pre-check (heuristic)
    if _contains_crisis_signal(entry.body):
        logger.warning(
            "process_ai_reflection: crisis signal detected in entry %s — signposting.",
            entry_id,
        )
        _store_crisis_signpost(entry)
        _alert_moderation(entry, source="heuristic")
        return

    # AI call
    reflection = generate_reflection(entry.body, entry.title)

    if reflection is None:
        # API failure — reset so the client can retry.
        logger.error("process_ai_reflection: AI call returned None for entry %s.", entry_id)
        entry.ai_reflection_requested = False
        entry.save(update_fields=["ai_reflection_requested", "updated_at"])
        return

    if reflection.strip() == "CRISIS_DETECTED":
        logger.warning(
            "process_ai_reflection: model flagged crisis in entry %s — signposting.",
            entry_id,
        )
        _store_crisis_signpost(entry)
        _alert_moderation(entry, source="model")
        return

    # Store the reflection
    entry.ai_reflection     = reflection
    entry.ai_reflection_at  = timezone.now()
    entry.save(update_fields=["ai_reflection", "ai_reflection_at", "updated_at"])
    logger.info("process_ai_reflection: reflection stored for entry %s.", entry_id)


_CRISIS_SIGNPOST = (
    "It sounds like you are going through something really difficult right now. "
    "Your feelings are valid and you deserve support.\n\n"
    "If you are thinking about harming yourself, please reach out:\n"
    "• **Crisis Text Line**: Text HOME to 741741\n"
    "• **International Association for Suicide Prevention**: https://www.iasp.info/resources/Crisis_Centres/\n"
    "• Contact your local emergency services or a trusted person in your life.\n\n"
    "You are not alone."
)


def _store_crisis_signpost(entry: "journal.models.JournalEntry") -> None:
    entry.ai_reflection     = _CRISIS_SIGNPOST
    entry.ai_reflection_at  = timezone.now()
    entry.save(update_fields=["ai_reflection", "ai_reflection_at", "updated_at"])


def _alert_moderation(entry: "journal.models.JournalEntry", source: str) -> None:
    """
    Notify the moderation team that a journal entry flagged a potential crisis.
    Non-fatal — any exception here is logged but not re-raised.
    """
    try:
        from django.core.mail import send_mail
        from django.conf import settings as django_settings

        moderation_email = getattr(django_settings, "MODERATION_EMAIL", "moderation@emovia.io")
        send_mail(
            subject=f"[CRISIS FLAG] Journal entry {entry.id} ({source})",
            message=(
                f"A potential crisis signal was detected in a journal entry.\n\n"
                f"Entry ID:  {entry.id}\n"
                f"Client ID: {entry.client_id}\n"
                f"Source:    {source}\n"
                f"Time:      {timezone.now().isoformat()}\n\n"
                "The client has been shown crisis resources. Please follow up."
            ),
            from_email    = getattr(django_settings, "DEFAULT_FROM_EMAIL", "noreply@emovia.io"),
            recipient_list = [moderation_email],
            fail_silently  = True,
        )
    except Exception as exc:
        logger.exception("_alert_moderation: failed to send alert for entry %s: %s", entry.id, exc)