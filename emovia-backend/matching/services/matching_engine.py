"""
matching/matching_engine.py

Peer selection logic, isolated from the view layer.
Swap this out for an AI/ML model when ready — the views don't change.
"""
from __future__ import annotations

import logging
import random
from typing import Optional

from users.models import PeerProfile, PeerStatus

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Topic synonym map — expand a topic to related tags for fuzzy matching
# ---------------------------------------------------------------------------

TOPIC_SYNONYMS: dict[str, list[str]] = {
    "anxiety":       ["anxious", "worry", "panic", "nervous", "stress"],
    "depression":    ["depressed", "sad", "hopeless", "empty", "unhappy"],
    "grief":         ["loss", "death", "mourning", "sorrow", "bereavement"],
    "trauma":        ["ptsd", "abuse", "assault", "accident", "flashback"],
    "burnout":       ["exhausted", "overwhelmed", "fatigue", "drained"],
    "relationships": ["partner", "marriage", "dating", "couple", "conflict"],
    "breakups":      ["divorce", "separation", "heartbreak"],
    "parenting":     ["children", "kids", "mother", "father", "baby"],
    "work_stress":   ["job", "career", "boss", "colleague", "deadline"],
    "identity":      ["self", "purpose", "values"],
    "loneliness":    ["alone", "isolated", "abandoned", "disconnected"],
    "sleep":         ["insomnia", "nightmare", "tired", "rest"],
    "vent":          ["anger", "frustration", "rage", "scream", "shout", "cry"],
}

VENT_TOPICS = frozenset(TOPIC_SYNONYMS["vent"] + ["vent"])


def _expand_topic(topic: str) -> set[str]:
    t = topic.lower().strip()
    expanded = {t}
    for key, synonyms in TOPIC_SYNONYMS.items():
        if t == key or t in synonyms:
            expanded.add(key)
            expanded.update(synonyms)
    return expanded


def _score_peer(peer: PeerProfile, expanded_topics: set[str], topic: str) -> float:
    peer_tags = set(peer.get_experience_tags())
    score     = 0.0

    # Exact match
    if topic.lower() in peer_tags:
        score += 10.0

    # Synonym / expanded match
    for et in expanded_topics:
        if et in peer_tags:
            score += 5.0

    # Partial string overlap (catch compound tags like "work_stress")
    for tag in peer_tags:
        for et in expanded_topics:
            if et in tag or tag in et:
                score += 2.0

    # Boost by quality signals
    score += float(peer.average_rating or 0) * 2.0
    score += min(peer.total_sessions / 10, 5.0)   # cap at +5

    return score


def find_best_peers(
    topic: str,
    exclude_peer_ids: Optional[list] = None,
    limit: int = 5,
) -> list[tuple[PeerProfile, float]]:
    """
    Return up to `limit` (peer, confidence_score) pairs ranked best-first.

    Returns an empty list if no peers are available — caller decides what
    to do (queue the client, return 404, etc.).
    """
    expanded = _expand_topic(topic)
    is_vent  = topic.lower() in VENT_TOPICS

    qs = PeerProfile.objects.filter(
        status            = PeerStatus.ACTIVE,
        is_available_now  = True,
        user__is_verified = True,
        user__is_active   = True,
        user__deleted_at__isnull = True,
    ).select_related("user")

    if exclude_peer_ids:
        qs = qs.exclude(user__id__in=exclude_peer_ids)

    if is_vent:
        qs = qs.filter(accepts_vent_sessions=True)

    scored: list[tuple[PeerProfile, float]] = []
    for peer in qs:
        s = _score_peer(peer, expanded, topic)
        scored.append((peer, s))

    scored.sort(key=lambda x: x[1], reverse=True)
    top = scored[:limit]

    if not top:
        logger.info("find_best_peers: no peers for topic=%s vent=%s", topic, is_vent)

    return top


def select_peer(
    topic: str,
    exclude_peer_ids: Optional[list] = None,
) -> tuple[Optional[PeerProfile], float]:
    """
    Select one peer.  Among the top 3 candidates, picks randomly to
    distribute load.  Returns (None, 0.0) if no candidates exist.
    """
    candidates = find_best_peers(topic, exclude_peer_ids=exclude_peer_ids, limit=3)
    if not candidates:
        return None, 0.0

    peer, raw_score = random.choice(candidates)

    # Normalise confidence to 0–1 range (heuristic)
    max_possible = 10 + 5 * len(TOPIC_SYNONYMS.get(topic.lower(), [])) + 5 + 5
    confidence   = min(raw_score / max(max_possible, 1), 1.0)

    return peer, round(confidence, 3)