"""
ai/models.py

Silent AI Intelligence Layer — text‑to‑signal conversion.

AI analyses chat messages, journal entries, and session transcripts,
producing structured JSON signals that feed triage, matching, notifications,
moderation, and analytics.  This app does NOT talk to users, give advice,
or replace any human decision.  It is purely a back‑end enrichment service.

Models
------
  AIProcessingTask       – idempotency guard & async task tracking
  AIEmotionDetection     – detected emotions with confidence scores
  AIIntentDetection      – extracted user intent (venting, advice‑seeking, etc.)
  AIRiskFlag             – risk signals fed directly into triage
  AITopicTag             – topic/subject classification (breakup, trauma, etc.)
  AIPeerContextSummary   – 3–6 line summary for peer supporters
  AISessionSummary       – compressed session summary for records
  AIMatchingInsight      – compatibility signals for the matching engine
  AIModerationSignal     – abuse, manipulation, unsafe content flags

Design principles
-----------------
  - UUIDs as PKs
  - Soft‑delete where audit needed (emotion/intent/… can be reprocessed)
  - All FK to User use SET_NULL to survive anonymisation
  - Source references stored as (source_type, source_id) for re‑analysis
  - Every model carries a `confidence` float (0‑1) & a `model_version` string
  - JSON fields for structured lists (emotions, topics) with PostgreSQL indexes
  - Thread‑safe via `select_for_update` on the processing task for idempotency
"""
from __future__ import annotations

import uuid
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

User = get_user_model()


# ---------------------------------------------------------------------------
# 1. Processing task (idempotency guard)
# ---------------------------------------------------------------------------
class ProcessingStatus(models.TextChoices):
    QUEUED     = 'queued',     _('Queued')
    PROCESSING = 'processing', _('Processing')
    COMPLETED  = 'completed',  _('Completed')
    FAILED     = 'failed',     _('Failed')
    SKIPPED    = 'skipped',    _('Skipped – duplicate or not needed')


class AIProcessingTask(models.Model):
    """
    Ensures each piece of content is analysed exactly once.
    The unique constraint on (source_type, source_id) prevents duplicates.

    Workflow:
      1. Signal calls `AIProcessingTask.objects.get_or_create(…)`.
      2. If created, a Celery task picks it up.
      3. Task sets status=PROCESSING, runs the analyses, creates result rows,
         then marks COMPLETED.

    This guarantees idempotency even under high load.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    source_type = models.CharField(
        max_length=20,
        choices=[
            ('journal_entry', 'Journal Entry'),
            ('chat_message',  'Chat Message'),
            ('session',       'Session transcript'),
        ],
        db_index=True,
    )
    source_id = models.UUIDField(
        db_index=True,
        help_text=_("UUID of the source object (JournalEntry.id, Message.id, etc.)"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_processing_tasks',
        help_text=_("The client whose content is being analysed."),
    )

    status = models.CharField(
        max_length=15,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.QUEUED,
        db_index=True,
    )
    error_message = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("AI processing task")
        verbose_name_plural = _("AI processing tasks")
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['source_type', 'source_id'],
                name='unique_ai_task_per_source',
            ),
        ]

    def __str__(self):
        return f"AI Task {self.id} [{self.source_type}:{self.source_id}]"

    @classmethod
    def enqueue(cls, source_type: str, source_id: str, user: User) -> 'AIProcessingTask':
        """Return the task (existing or new) for a source."""
        task, created = cls.objects.get_or_create(
            source_type=source_type,
            source_id=source_id,
            defaults={'user': user},
        )
        return task


# ---------------------------------------------------------------------------
# 2. Emotion detection
# ---------------------------------------------------------------------------
class EmotionLabel(models.TextChoices):
    ANXIETY      = 'anxiety',       _('Anxiety')
    SADNESS      = 'sadness',       _('Sadness')
    ANGER        = 'anger',         _('Anger')
    HOPELESSNESS = 'hopelessness',  _('Hopelessness')
    STRESS       = 'stress',        _('Stress')
    LONELINESS   = 'loneliness',    _('Loneliness')
    GRIEF        = 'grief',         _('Grief')
    RELIEF       = 'relief',        _('Relief')
    GRATITUDE    = 'gratitude',     _('Gratitude')
    NEUTRAL      = 'neutral',       _('Neutral')
    NUMBNESS     = 'numbness',      _('Numbness')
    FEAR         = 'fear',          _('Fear')


class AIEmotionDetection(models.Model):
    """
    One row per source text. The `emotions` JSON field stores a list of
    detected emotions, each with a confidence score.

    Example:
      [
        {"label": "sadness", "confidence": 0.91},
        {"label": "loneliness", "confidence": 0.78},
      ]

    The `primary_emotion` is the highest‑confidence label for fast queries.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.OneToOneField(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='emotion_detection',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_emotion_detections',
    )

    emotions = models.JSONField(
        default=list,
        help_text=_("List of {label, confidence} dicts."),
    )
    primary_emotion = models.CharField(
        max_length=20, choices=EmotionLabel.choices, null=True, blank=True, db_index=True,
    )
    overall_sentiment_score = models.FloatField(
        null=True, blank=True,
        validators=[MinValueValidator(-1.0), MaxValueValidator(1.0)],
        help_text=_("Negative → positive sentiment score."),
    )

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI emotion detection")
        verbose_name_plural = _("AI emotion detections")
        indexes = [
            models.Index(fields=['user', 'primary_emotion']),
        ]

    def __str__(self):
        return f"Emotion {self.id} – {self.primary_emotion or 'mixed'}"


# ---------------------------------------------------------------------------
# 3. Intent extraction
# ---------------------------------------------------------------------------
class IntentLabel(models.TextChoices):
    VENTING        = 'venting',        _('Venting')
    SEEKING_ADVICE = 'seeking_advice', _('Seeking advice')
    SEEKING_COMFORT= 'seeking_comfort',_('Seeking comfort')
    SHARING        = 'sharing',        _('Sharing a story')
    CRISIS         = 'crisis',         _('Crisis signal')
    REFLECTION     = 'reflection',     _('Reflection / journalling')
    UNCLEAR        = 'unclear',        _('Unclear intent')


class AIIntentDetection(models.Model):
    """
    One row per source. Stores a list of intents with confidences.
    `primary_intent` is the highest‑confidence intent.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.OneToOneField(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='intent_detection',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_intent_detections',
    )

    intents = models.JSONField(
        default=list,
        help_text=_("List of {label, confidence} dicts."),
    )
    primary_intent = models.CharField(
        max_length=20, choices=IntentLabel.choices, null=True, blank=True, db_index=True,
    )

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI intent detection")
        verbose_name_plural = _("AI intent detections")
        indexes = [
            models.Index(fields=['user', 'primary_intent']),
        ]

    def __str__(self):
        return f"Intent {self.id} – {self.primary_intent or 'unclear'}"


# ---------------------------------------------------------------------------
# 4. Risk flagging (feeds triage)
# ---------------------------------------------------------------------------
class RiskFlagType(models.TextChoices):
    SELF_HARM       = 'self_harm',       _('Self‑harm indicator')
    SUICIDE_IDEATION = 'suicide_ideation',_('Suicidal ideation')
    CRISIS_LANGUAGE  = 'crisis_language', _('General crisis language')
    VIOLENCE         = 'violence',        _('Violence towards others')
    ABUSE_DISCLOSURE = 'abuse_disclosure',_('Disclosure of abuse')


class AIRiskFlag(models.Model):
    """
    A risk signal detected in user text. Feeds directly into the triage app
    to create a TriageAssessment if the confidence exceeds a threshold.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='risk_flags',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_risk_flags',
    )

    flag_type = models.CharField(max_length=25, choices=RiskFlagType.choices, db_index=True)
    confidence = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
    )
    snippet = models.TextField(
        blank=True,
        help_text=_("Anonymised text snippet that triggered the flag."),
    )

    # Was this flag automatically sent to triage?
    escalated_to_triage = models.BooleanField(default=False, db_index=True)
    triage_assessment_id = models.UUIDField(
        null=True, blank=True,
        help_text=_("UUID of the TriageAssessment created from this flag."),
    )

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI risk flag")
        verbose_name_plural = _("AI risk flags")
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'flag_type']),
            models.Index(fields=['escalated_to_triage']),
        ]

    def __str__(self):
        return f"RiskFlag {self.id} – {self.flag_type} (c={self.confidence:.2f})"


# ---------------------------------------------------------------------------
# 5. Topic tagging
# ---------------------------------------------------------------------------
class AITopicTag(models.Model):
    """
    Topic classification of the text (breakup, loneliness, trauma, etc.).
    Multiple topics can be assigned per source.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='topic_tags',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_topic_tags',
    )

    topics = models.JSONField(
        default=list,
        help_text=_("List of topic strings (e.g. ['breakup', 'stress', 'work'])."),
    )

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI topic tag")
        verbose_name_plural = _("AI topic tags")

    def __str__(self):
        return f"Topics {self.id} – {', '.join(self.topics[:3])}…"


# ---------------------------------------------------------------------------
# 6. Peer context summary
# ---------------------------------------------------------------------------
class AIPeerContextSummary(models.Model):
    """
    A short, human‑readable summary (3–6 lines) that gives a peer supporter
    quick context about the client they’re about to connect with.

    Example:
      "Sarah has been feeling isolated after a recent breakup. She struggles
       with low mood in the evenings and values a listener who is patient
       and non‑judgemental. She isn’t currently in crisis."
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.OneToOneField(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='peer_context_summary',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_peer_context_summaries',
    )

    summary_text = models.TextField()

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI peer context summary")
        verbose_name_plural = _("AI peer context summaries")

    def __str__(self):
        return f"PeerContext {self.id} for user {self.user_id}"


# ---------------------------------------------------------------------------
# 7. Session summarisation
# ---------------------------------------------------------------------------
class AISessionSummary(models.Model):
    """
    Compresses a full chat session transcript into key points for after‑action
    review and analytics.  Stored as a list of bullet‑point strings.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.OneToOneField(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='session_summary',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_session_summaries',
    )

    key_points = models.JSONField(
        default=list,
        help_text=_("List of summarised key points."),
    )
    full_summary = models.TextField(
        blank=True,
        help_text=_("A longer paragraph summary if needed."),
    )

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI session summary")
        verbose_name_plural = _("AI session summaries")

    def __str__(self):
        return f"SessionSummary {self.id} for user {self.user_id}"


# ---------------------------------------------------------------------------
# 8. Matching insight
# ---------------------------------------------------------------------------
class AIMatchingInsight(models.Model):
    """
    Compatibility signals that feed the matching engine.
    Derived from aggregated AI analysis of a user’s past content.

    Fields:
      support_style_scores  – JSON dict mapping style → weight
      emotional_needs       – list of top emotional needs
      communication_tone    – conversational tone descriptor
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.OneToOneField(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='matching_insight',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_matching_insights',
    )

    support_style_scores = models.JSONField(
        default=dict,
        help_text=_("{'warmth': 0.8, 'directness': 0.3, 'humour': 0.1}"),
    )
    emotional_needs = models.JSONField(
        default=list,
        help_text=_("List of top emotional need labels."),
    )
    communication_tone = models.CharField(max_length=50, blank=True)

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI matching insight")
        verbose_name_plural = _("AI matching insights")

    def __str__(self):
        return f"MatchingInsight {self.id} for user {self.user_id}"


# ---------------------------------------------------------------------------
# 9. Moderation signal
# ---------------------------------------------------------------------------
class ModerationFlagType(models.TextChoices):
    ABUSIVE        = 'abusive',        _('Abusive language')
    HARASSMENT     = 'harassment',     _('Harassment')
    MANIPULATION   = 'manipulation',   _('Manipulative behaviour')
    INAPPROPRIATE  = 'inappropriate',  _('Inappropriate content')
    UNSAFE_DISCLOSURE = 'unsafe_disclosure', _('Disclosure of sensitive info')


class AIModerationSignal(models.Model):
    """
    Flags content that may require moderator review.
    These feed the moderation app and can also trigger automatic warnings
    in the chat consumer.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(
        AIProcessingTask,
        on_delete=models.CASCADE,
        related_name='moderation_signals',
    )
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_moderation_signals',
    )

    flag_type = models.CharField(
        max_length=25,
        choices=ModerationFlagType.choices,
        db_index=True,
    )
    confidence = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(1.0)],
    )
    reason = models.TextField(blank=True)

    escalated_to_moderation = models.BooleanField(default=False, db_index=True)

    model_version = models.CharField(max_length=30, default='v0.1')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("AI moderation signal")
        verbose_name_plural = _("AI moderation signals")
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'flag_type']),
        ]

    def __str__(self):
        return f"ModSignal {self.id} – {self.flag_type} (c={self.confidence:.2f})"
# =========================================================================
# 10. Async task logging (for Celery tasks)
# =========================================================================
class AsyncTaskLog(models.Model):
    """
    Logs every execution of an async Celery task (triage pipeline, webhook, cleanup).
    Used for monitoring, debugging, and analytics.

    Fields:
        task_id: Celery task UUID (or custom internal ID)
        user: user who triggered the task (if applicable)
        task_name: name of the task (e.g., 'triage_pipeline', 'deliver_webhook')
        status: success | failure | partial_failure
        duration_seconds: execution time
        error_message: if failed, store exception string
        risk_level: if the task processed risk assessment, store the result
        transcript_preview: first 200 chars of input (for debugging, redacted)
        created_at: timestamp
    """
    class TaskStatus(models.TextChoices):
        SUCCESS = 'success', _('Success')
        FAILURE = 'failure', _('Failure')
        PARTIAL = 'partial_failure', _('Partial failure')

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task_id = models.CharField(max_length=100, db_index=True, help_text="Celery task ID or custom ID")
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_async_task_logs',
    )
    task_name = models.CharField(max_length=100, db_index=True)
    status = models.CharField(max_length=20, choices=TaskStatus.choices, db_index=True)
    duration_seconds = models.FloatField(default=0.0)
    error_message = models.TextField(blank=True)
    risk_level = models.CharField(max_length=20, blank=True, db_index=True)
    transcript_preview = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Async task log")
        verbose_name_plural = _("Async task logs")
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['task_name', 'status']),
            models.Index(fields=['user', 'created_at']),
        ]

    def __str__(self):
        return f"AsyncLog {self.task_name} ({self.task_id[:8]}) – {self.status}"


# =========================================================================
# 11. Dead Letter Queue (DLQ) for permanently failed tasks
# =========================================================================
class DeadLetterLog(models.Model):
    """
    Stores tasks that failed permanently (after all retries) or
    that cannot be retried. Used for manual inspection and replay.

    Fields:
        task_id: original task identifier
        user_id: user ID (may be None if user deleted)
        task_name: name of the failed task
        exception: exception class/string
        traceback: full traceback (truncated)
        payload: JSON representation of task arguments
        retries_attempted: number of retries before final failure
        resolved: whether an operator has handled this DLQ entry
        created_at: timestamp
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task_id = models.CharField(max_length=100, db_index=True)
    user_id = models.IntegerField(null=True, blank=True, help_text="User ID (may be stale)")
    task_name = models.CharField(max_length=100, db_index=True)
    exception = models.TextField()
    traceback = models.TextField(blank=True)
    payload = models.JSONField(default=dict)
    retries_attempted = models.PositiveSmallIntegerField(default=0)
    resolved = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Dead letter log")
        verbose_name_plural = _("Dead letter logs")
        ordering = ['-created_at']

    def __str__(self):
        return f"DLQ {self.task_name} ({self.task_id[:8]}) – {self.exception[:50]}"


# =========================================================================
# 12. Triage request log (optional – for API auditing)
# =========================================================================
class TriageRequestLog(models.Model):
    """
    Logs every HTTP request to the triage API.
    Useful for billing, analytics, and compliance.

    Fields:
        user: authenticated user
        transcript_preview: first 200 chars of input (redacted for privacy)
        risk_level: risk level returned by pipeline
        processing_time_seconds: total pipeline time
        ip_address: client IP (anonymised if needed)
        created_at: timestamp
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='ai_triage_request_logs',
    )
    transcript_preview = models.CharField(max_length=200, blank=True)
    risk_level = models.CharField(max_length=20, blank=True, db_index=True)
    processing_time_seconds = models.FloatField(default=0.0)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = _("Triage request log")
        verbose_name_plural = _("Triage request logs")
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'created_at']),
            models.Index(fields=['risk_level']),
        ]

    def __str__(self):
        return f"TriageReq {self.user_id} at {self.created_at} – {self.risk_level or 'no_risk'}"