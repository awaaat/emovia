"""
ai/services/summarization.py

Production-grade summarization engine for peer support context and session summaries.
Stateless, template‑based (LLM‑replaceable interface).

Handles:
- Empty/missing signals, soft‑deleted users, very short/long texts
- Confidence filtering for emotions/intents
- Malformed input (logs error, falls back gracefully)
- Large transcripts (truncates safely)
"""

from __future__ import annotations

import logging
import re
from typing import List, Dict, Optional, Any

from django.contrib.auth import get_user_model

User = get_user_model()
logger = logging.getLogger(__name__)

# Configuration
DEFAULT_CONFIDENCE_THRESHOLD = 0.6
MAX_TRANSCRIPT_CHARS = 10_000
MAX_BULLET_POINTS = 5


class SummarizationEngine:
    """Stateless, safe summarization with fallbacks for every edge case."""

    # ------------------------------------------------------------------
    # Peer context summary (for supporter pre‑chat)
    # ------------------------------------------------------------------
    @staticmethod
    def generate_peer_context(
        user: Optional[User],
        text: str,
        emotions: Optional[List[Dict[str, Any]]] = None,
        intents: Optional[List[Dict[str, Any]]] = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ) -> str:
        """
        Returns a 1‑2 sentence warm summary for a peer supporter.

        Args:
            user: Django User (may be None or soft‑deleted)
            text: raw user input (used only if no signals survive threshold)
            emotions: list of dicts with 'label' and 'confidence'
            intents: list of dicts with 'label' and 'confidence'
            confidence_threshold: minimum confidence to consider a signal
        """
        # Validate inputs
        if not isinstance(text, str):
            text = ""
        if not emotions:
            emotions = []
        if not intents:
            intents = []

        # Filter by confidence and ensure dict structure
        try:
            valid_emotions = [
                e for e in emotions
                if isinstance(e, dict) and e.get('confidence', 0) >= confidence_threshold
            ]
            valid_intents = [
                i for i in intents
                if isinstance(i, dict) and i.get('confidence', 0) >= confidence_threshold
            ]
        except Exception as e:
            logger.error(f"Error filtering emotions/intents: {e}", exc_info=True)
            valid_emotions, valid_intents = [], []

        name = SummarizationEngine._get_user_display_name(user)
        emotion_phrase = SummarizationEngine._format_emotions(valid_emotions)
        intent_phrase = SummarizationEngine._format_intents(valid_intents)

        # Build core statement
        if valid_emotions:
            core = f"{name} is currently feeling {emotion_phrase}."
        else:
            core = f"{name} has shared something with us."

        # Intent line (only if high‑confidence intents exist)
        intent_line = ""
        if valid_intents:
            intent_line = f" They seem to be {intent_phrase}."

        # Supportive suggestion (no duplication)
        suggestion = SummarizationEngine._get_suggestion(valid_emotions, valid_intents)

        # Fallback if text is extremely short and no signals
        if not valid_emotions and not valid_intents and len(text.split()) < 5:
            suggestion = " They haven't shared much yet – start with an open question."

        return f"{core}{intent_line} {suggestion}".strip()

    @staticmethod
    def _get_suggestion(emotions: List[Dict], intents: List[Dict]) -> str:
        """Return a single actionable suggestion for the peer."""
        # Check intents first
        primary_intent = intents[0]['label'].lower() if intents else None
        if primary_intent == "venting":
            return "Listening without giving advice is key."
        if primary_intent == "seeking advice":
            return "Gentle guidance may help, but avoid being prescriptive."

        # Then emotions
        primary_emotion = emotions[0]['label'].lower() if emotions else None
        if primary_emotion in ('anxiety', 'fear', 'stress'):
            return "A calm, grounding presence could help them feel safe."
        if primary_emotion in ('sadness', 'grief', 'loneliness'):
            return "Warmth and empathy will go a long way right now."
        if primary_emotion in ('anger', 'frustration'):
            return "Allow them to express themselves without judgement."

        # Default
        return "Approach with warmth and active listening."

    # ------------------------------------------------------------------
    # Session summary (key bullet points, now AI‑signal‑aware)
    # ------------------------------------------------------------------
    @staticmethod
    def generate_session_summary(
        text: str,
        emotions: Optional[List[Dict]] = None,
        intents: Optional[List[Dict]] = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    ) -> List[str]:
        """
        Extract 3‑5 bullet points from a session transcript.
        Prioritises sentences that match detected emotions/intents.

        Args:
            text: full transcript (may be long)
            emotions, intents: optional AI signals to guide extraction
            confidence_threshold: minimum signal confidence to use
        """
        if not text or not text.strip():
            return ["No content to summarise."]

        # Truncate for performance
        if len(text) > MAX_TRANSCRIPT_CHARS:
            logger.warning(f"Truncating long transcript from {len(text)} to {MAX_TRANSCRIPT_CHARS} chars")
            text = text[:MAX_TRANSCRIPT_CHARS]

        # Split into sentences
        try:
            sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', text) if s.strip()]
        except Exception as e:
            logger.error(f"Error splitting transcript: {e}")
            return ["Unable to parse session content."]

        if not sentences:
            return ["The session transcript appears empty."]

        # Build keyword set from high‑confidence signals (if any)
        signal_words = set()
        if emotions:
            for e in emotions:
                if isinstance(e, dict) and e.get('confidence', 0) >= confidence_threshold:
                    label = e.get('label', '').lower().replace('_', ' ')
                    signal_words.add(label)
        if intents:
            for i in intents:
                if isinstance(i, dict) and i.get('confidence', 0) >= confidence_threshold:
                    label = i.get('label', '').lower().replace('_', ' ')
                    signal_words.add(label)

        # Fallback keywords if no signals provided
        if not signal_words:
            signal_words = {
                "feel", "felt", "feeling", "because", "need", "want",
                "help", "lost", "alone", "scared", "cried", "angry",
                "frustrated", "overwhelmed", "grateful", "suicide", "harm"
            }

        # Score each sentence by number of matching signal words
        scored = []
        for s in sentences:
            s_lower = s.lower()
            score = sum(1 for w in signal_words if w in s_lower)
            if score > 0:
                scored.append((score, s))

        # Sort by score desc, then take top sentences (unique)
        scored.sort(key=lambda x: x[0], reverse=True)
        unique_sentences = []
        for _, sent in scored:
            if sent not in unique_sentences:
                unique_sentences.append(sent)
            if len(unique_sentences) >= MAX_BULLET_POINTS:
                break

        # If no sentence scored >0, fallback to longest 3 sentences
        if not unique_sentences:
            unique_sentences = sorted(sentences, key=len, reverse=True)[:3]

        return unique_sentences[:MAX_BULLET_POINTS]

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _get_user_display_name(user: Optional[User]) -> str:
        """Safely return a display name (never 'None', never empty)."""
        try:
            if not user:
                return "This user"
            # Soft‑delete check (common pattern)
            if hasattr(user, 'deleted_at') and user.deleted_at:
                return "This user"
            if user.first_name and user.first_name.strip():
                return user.first_name.strip()
            if user.email:
                return user.email.split("@")[0]
        except Exception as e:
            logger.warning(f"Error accessing user data: {e}")
        return "This user"

    @staticmethod
    def _format_emotions(emotions: List[Dict]) -> str:
        """Convert filtered emotion list to readable string."""
        if not emotions:
            return "neutral"
        labels = [e['label'].replace('_', ' ') for e in emotions[:2]]
        if len(labels) == 1:
            return labels[0]
        return f"{labels[0]} and {labels[1]}"

    @staticmethod
    def _format_intents(intents: List[Dict]) -> str:
        """Convert filtered intent list to friendly phrase."""
        if not intents:
            return "sharing their thoughts"
        primary = intents[0]['label'].lower().replace('_', ' ')
        intent_map = {
            "venting": "wanting to vent",
            "seeking advice": "looking for advice",
            "seeking comfort": "seeking comfort",
            "sharing": "sharing a personal story",
            "crisis": "in crisis",
            "reflection": "reflecting on their experience",
        }
        return intent_map.get(primary, primary)