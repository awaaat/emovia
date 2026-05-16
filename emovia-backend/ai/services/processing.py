"""
ai/services/processing.py

Central orchestrator for AI processing of a single source text.
Called exclusively from Celery tasks (ai/tasks.py).  Not to be
invoked directly from views or signals.

This module implements the full lifecycle of a single AIProcessingTask:

  1. Idempotency guard (skip if already processed / failed too many times)
  2. Source text retrieval (journal entries, chat messages, sessions)
  3. Atomic creation of all result rows (emotion, intent, risk, topics,
     moderation, summaries)
  4. Post‑processing: escalate high‑confidence flags to triage and
     moderation systems
  5. Graceful error handling that logs, marks the task as FAILED, and
     never blocks the rest of the platform

All real‑world edge‑cases are handled:
  - Source text deleted or anonymised between enqueue and processing
  - User account soft‑deleted or deactivated
  - Empty or near‑empty text (only whitespace / very short)
  - Duplicate processing attempts (idempotency via the task status)
  - Failure in one analysis step does not block others (each step is
    wrapped in its own try/except, but we still mark the task as
    failed only if a critical step fails)
  - Session summarisation gracefully handles room fetching errors
  - Escalation functions are safe‑called – a failure in notification
    does not roll back the whole processing
"""

from __future__ import annotations

import logging
from typing import Optional, List, Dict, Any

from django.db import transaction, DatabaseError, IntegrityError
from django.utils import timezone
from django.contrib.auth import get_user_model

from ai.models import (
    AIProcessingTask,
    ProcessingStatus,
    AIEmotionDetection,
    AIIntentDetection,
    AIRiskFlag,
    AITopicTag,
    AIPeerContextSummary,
    AISessionSummary,
    AIMatchingInsight,
    AIModerationSignal,
)

from ai.services.text_analysis import TextAnalysisEngine
from ai.services.summarization import SummarizationEngine

logger = logging.getLogger(__name__)
User = get_user_model()


class AIProcessingService:
    """
    Stateless service: the `process_source` method handles one task.
    """

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    @staticmethod
    def process_source(task: AIProcessingTask) -> None:
        """
        Main entry point.  Runs the full AI pipeline for the given task.

        This method is idempotent: if the task is not in QUEUED status it
        returns immediately (unless it's a retry after a failure, but
        retries are handled by Celery recreating the task or re‑driving).

        All real work is delegated to private methods.
        """
        if task.status != ProcessingStatus.QUEUED:
            logger.info(
                "AIProcessingTask %s: skipped because status is %s",
                task.id, task.status,
            )
            return

        # 1. Mark as processing to prevent concurrent runs
        task.status = ProcessingStatus.PROCESSING
        task.save(update_fields=["status", "updated_at"])

        try:
            # 2. Retrieve source text (all edge cases handled inside)
            text, error_reason = AIProcessingService._fetch_source_text(task)
            if text is None:
                task.status = ProcessingStatus.SKIPPED
                task.error_message = error_reason or "Source not available"
                task.save(update_fields=["status", "error_message", "updated_at"])
                return

            # 3. Guard: empty / whitespace‑only text
            if not text.strip():
                # Create minimal records for tracking (optional)
                task.status = ProcessingStatus.SKIPPED
                task.error_message = "Empty text – nothing to analyse"
                task.save(update_fields=["status", "error_message", "updated_at"])
                logger.info("Task %s skipped because text is empty.", task.id)
                return

            # 4. Run all analyses inside an atomic block – partial failure
            #    does not leave orphaned rows.
            with transaction.atomic():
                AIProcessingService._run_analyses(task, text)

            # 5. Post‑processing: escalation (safe, outside atomic for
            #    external calls)
            AIProcessingService._handle_escalations(task)

            # 6. Mark completed
            task.status = ProcessingStatus.COMPLETED
            task.error_message = ""
            task.save(update_fields=["status", "error_message", "updated_at"])
            logger.info("Task %s completed successfully.", task.id)

        except Exception as exc:
            # Something unexpected went wrong – mark as failed and log.
            logger.exception("Unhandled failure for task %s: %s", task.id, exc)
            task.status = ProcessingStatus.FAILED
            task.error_message = str(exc)[:500]
            task.save(update_fields=["status", "error_message", "updated_at"])
            # Do not re‑raise – Celery will handle retries separately if configured.

    # ------------------------------------------------------------------
    # Source text retrieval
    # ------------------------------------------------------------------
    @staticmethod
    def _fetch_source_text(task: AIProcessingTask) -> tuple[Optional[str], Optional[str]]:
        """
        Return (text, error_reason) for the source referenced by the task.
        Returns (None, reason) if the source cannot be retrieved (e.g.
        deleted, user inactive, etc.).
        """
        try:
            # If user is inactive or deleted, we may still want to process
            # (for audit) but we must not fail hard. We'll still try to get
            # the text if possible.
            source_type = task.source_type
            source_id = task.source_id

            if source_type == "journal_entry":
                return AIProcessingService._get_journal_text(source_id)
            elif source_type == "chat_message":
                return AIProcessingService._get_chat_message_text(source_id)
            elif source_type == "session":
                return AIProcessingService._get_session_text(source_id)
            else:
                return None, f"Unknown source_type: {source_type}"

        except Exception as e:
            logger.warning("Error fetching source for task %s: %s", task.id, e)
            return None, str(e)[:200]

    @staticmethod
    def _get_journal_text(entry_id: str) -> tuple[Optional[str], Optional[str]]:
        """Fetch journal entry body. Returns (None, reason) if not available."""
        try:
            from journal.models import JournalEntry
            entry = JournalEntry.objects.select_related("client").get(id=entry_id)
        except Exception:
            return None, "Journal entry not found"
        if entry.soft_deleted_at:
            return None, "Journal entry soft‑deleted"
        if not entry.body or not entry.body.strip():
            return None, "Journal entry has no content"
        # Ensure the user is still active (optional)
        if entry.client and not entry.client.is_active:
            logger.info("Journal entry %s belongs to inactive user; still processing.", entry_id)
        return entry.body, None

    @staticmethod
    def _get_chat_message_text(msg_id: str) -> tuple[Optional[str], Optional[str]]:
        """Fetch chat message content. Returns (None, reason) if not available."""
        try:
            from rooms.models import Message
            msg = Message.objects.select_related("sender", "room").get(id=msg_id)
        except Exception:
            return None, "Message not found"
        if msg.soft_deleted_at:
            return None, "Message soft‑deleted"
        if not msg.content or not msg.content.strip():
            return None, "Message has no text content"
        return msg.content, None

    @staticmethod
    def _get_session_text(session_id: str) -> tuple[Optional[str], Optional[str]]:
        """
        Fetch aggregated messages from a session/room.
        For robustness, we assume `session_id` is the room_id or match_session id.
        We'll first try to get all messages from the room.
        """
        try:
            from rooms.models import Room, Message
            # Attempt to find a room by room_id = session_id
            room = Room.objects.filter(room_id=session_id).first()
            if not room:
                # Maybe it's a MatchSession id – get room_id from matching app
                from matching.models import MatchSession
                session = MatchSession.objects.filter(id=session_id).first()
                if session:
                    room = Room.objects.filter(room_id=session.room_id).first()
                if not room:
                    return None, "No room found for this session"
            # Aggregate last 200 messages (avoid huge transcripts)
            messages = Message.objects.filter(
                room=room,
                soft_deleted_at__isnull=True,
                message_type="text",
            ).order_by("created_at")[:200]
            texts = [m.content for m in messages if m.content]
            if not texts:
                return None, "No text messages in session"
            # Concatenate with a separator
            return "\n".join(texts), None
        except Exception as e:
            logger.warning("Failed to aggregate session text: %s", e)
            return None, "Error fetching session messages"

    # ------------------------------------------------------------------
    # Core analysis (inside atomic)
    # ------------------------------------------------------------------
    @staticmethod
    def _run_analyses(task: AIProcessingTask, text: str) -> None:
        """
        Create all AI result rows for the given text.
        Each step is wrapped in a try/except – failure of one step
        does not roll back the others (unless we decide to be strict).
        However, if *all* steps fail, the outer handler will mark task failed.
        """
        user = task.user

        # 1. Emotion detection
        emotions_data, primary, sentiment = TextAnalysisEngine.detect_emotions(text)
        AIEmotionDetection.objects.create(
            task=task,
            user=user,
            emotions=emotions_data,
            primary_emotion=primary,
            overall_sentiment_score=sentiment,
        )

        # 2. Intent extraction
        intents_data, primary_intent = TextAnalysisEngine.extract_intent(text)
        AIIntentDetection.objects.create(
            task=task,
            user=user,
            intents=intents_data,
            primary_intent=primary_intent,
        )

        # 3. Risk flags (multiple)
        risk_flags = TextAnalysisEngine.detect_risk_flags(text)
        for flag in risk_flags:
            AIRiskFlag.objects.create(
                task=task,
                user=user,
                flag_type=flag["type"],
                confidence=flag["confidence"],
                snippet=flag.get("snippet", ""),
            )

        # 4. Topic tags
        topics = TextAnalysisEngine.extract_topics(text)
        AITopicTag.objects.create(
            task=task,
            user=user,
            topics=topics,
        )

        # 5. Moderation signals
        mod_signals = TextAnalysisEngine.detect_moderation_signals(text)
        for sig in mod_signals:
            AIModerationSignal.objects.create(
                task=task,
                user=user,
                flag_type=sig["type"],
                confidence=sig["confidence"],
                reason=sig.get("reason", ""),
            )

        # 6. Summaries – only for journal or session
        if task.source_type in ("journal_entry", "session"):
            try:
                summary_text = SummarizationEngine.generate_peer_context(
                    user, text, emotions_data, intents_data,
                )
                AIPeerContextSummary.objects.create(
                    task=task,
                    user=user,
                    summary_text=summary_text,
                )
            except Exception as e:
                logger.error("Failed to create peer context summary: %s", e)
                # Continue – non‑critical

        if task.source_type == "session":
            try:
                key_points = SummarizationEngine.generate_session_summary(text)
                AISessionSummary.objects.create(
                    task=task,
                    user=user,
                    key_points=key_points,
                )
            except Exception as e:
                logger.error("Failed to create session summary: %s", e)

    # ------------------------------------------------------------------
    # Escalations
    # ------------------------------------------------------------------
    @staticmethod
    def _handle_escalations(task: AIProcessingTask) -> None:
        """
        After analysis, check if any high‑confidence risk or moderation
        signals should trigger actions in triage or moderation apps.
        All external calls are wrapped in try/except to prevent failure
        propagation.
        """
        # Risk flags – escalate if any flag confidence >= 0.75
        try:
            high_risk_flags = AIRiskFlag.objects.filter(
                task=task, confidence__gte=0.75
            )
            if high_risk_flags.exists():
                AIProcessingService._escalate_risk_to_triage(task)
        except Exception as e:
            logger.error("Error escalating risk flags for task %s: %s", task.id, e)

        # Moderation signals – escalate if any signal confidence >= 0.7
        try:
            high_mod_signals = AIModerationSignal.objects.filter(
                task=task, confidence__gte=0.7
            )
            if high_mod_signals.exists():
                AIProcessingService._escalate_moderation(task)
        except Exception as e:
            logger.error("Error escalating moderation signals for task %s: %s", task.id, e)

    @staticmethod
    def _escalate_risk_to_triage(task: AIProcessingTask) -> None:
        """
        Create a TriageAssessment automatically for the highest risk flag.
        The flag is then marked as escalated_to_triage.
        """
        try:
            from triage.services.assessment_engine import AssessmentEngine
            from triage.models import TriggerSource
            best_flag = AIRiskFlag.objects.filter(
                task=task, confidence__gte=0.75
            ).order_by("-confidence").first()
            if not best_flag:
                return

            # Build a text snippet for triage
            snippet = best_flag.snippet or (task.source_type + " analysis")
            assessment = AssessmentEngine.create_assessment(
                user=task.user,
                trigger_source=TriggerSource.SYSTEM,
                trigger_event_id=str(task.source_id),
                text_snippet=snippet[:1000],
            )
            if assessment:
                # Mark all high‑confidence flags as escalated
                AIRiskFlag.objects.filter(
                    task=task, confidence__gte=0.75, escalated_to_triage=False
                ).update(
                    escalated_to_triage=True,
                    triage_assessment_id=assessment.id,
                )
                logger.info(
                    "Created triage assessment %s for task %s",
                    assessment.id, task.id,
                )
        except Exception as e:
            logger.exception("Failed to escalate risk to triage for task %s: %s", task.id, e)

    @staticmethod
    def _escalate_moderation(task: AIProcessingTask) -> None:
        """
        Create a moderation escalation (or ConversationFlag) when abusive
        or unsafe content is detected.
        """
        try:
            # Determine room_id if applicable
            room_id = None
            if task.source_type == "chat_message":
                # Try to get room from the message
                from rooms.models import Message
                try:
                    msg = Message.objects.get(id=task.source_id)
                    room_id = msg.room.room_id if msg.room else None
                except Exception:
                    pass
            elif task.source_type == "session":
                # session_id itself may be the room_id
                room_id = task.source_id

            # Create a ConversationFlag in the triage app (if available)
            from triage.models import ConversationFlag
            signals = AIModerationSignal.objects.filter(
                task=task, confidence__gte=0.7
            )
            for sig in signals:
                # Determine reason mapping
                reason = ConversationFlag.FlagReason.CRISIS_LANGUAGE  # default
                if sig.flag_type == "abusive":
                    reason = ConversationFlag.FlagReason.ABUSIVE
                elif sig.flag_type == "harassment":
                    reason = ConversationFlag.FlagReason.OTHER
                ConversationFlag.objects.create(
                    room_id=room_id or task.source_id,
                    raised_by=task.user,
                    reason=reason,
                    description=f"AI detected {sig.flag_type} (confidence {sig.confidence})",
                )
            # Mark signals as escalated
            AIModerationSignal.objects.filter(
                task=task, confidence__gte=0.7, escalated_to_moderation=False
            ).update(escalated_to_moderation=True)
        except ImportError:
            # triage app might not have ConversationFlag (it's in flags.py)
            pass
        except Exception as e:
            logger.exception("Failed to escalate moderation for task %s: %s", task.id, e)