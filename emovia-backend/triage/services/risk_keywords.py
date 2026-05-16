"""
triage/services/risk_keywords.py

Text analysis for risk detection.
Currently a weighted keyword matcher; replace with ML later.
"""
from __future__ import annotations

from typing import Tuple, List
import re
from triage.models import RiskLevel

PATTERNS = {
    RiskLevel.CRITICAL: [
        r'\b(suicide|kill myself|end my life|want to die|planning to (hurt|harm|kill) myself|going to (end|take) my life)\b',
        r'\b(hang myself|overdose|jump off|shoot myself|drown myself)\b',
    ],
    RiskLevel.HIGH: [
        r'\b(self[- ]?harm|hurt myself|cut myself|burn myself)\b',
        r"\b(can['’]t go on|not worth living|wish I (wasn['’]t|weren['’]t) alive|better off dead)\b",
    ],
    RiskLevel.MODERATE: [
        r'\b(depressed|anxious|panic attack|breakdown|overwhelmed|can[’\']t cope|falling apart)\b',
    ],
    RiskLevel.LOW: [
        r'\b(stressed|sad|lonely|isolated|numb|exhausted|burnt out)\b',
    ],
}

def analyze_text(text: str) -> Tuple[str, float, List[str]]:
    if not text or not text.strip():
        return RiskLevel.NONE, 0.0, []

    text_lower = text.lower()
    max_level = RiskLevel.NONE
    max_score = 0.0
    factors = set()

    for level, patterns in PATTERNS.items():
        for pat in patterns:
            if re.search(pat, text_lower, re.IGNORECASE):
                factors.add(pat[:50])
                score = {
                    RiskLevel.CRITICAL: 1.0,
                    RiskLevel.HIGH: 0.8,
                    RiskLevel.MODERATE: 0.5,
                    RiskLevel.LOW: 0.2,
                }.get(level, 0.1)
                if score > max_score:
                    max_level, max_score = level, score

    if max_level == RiskLevel.NONE:
        return RiskLevel.NONE, 0.0, []

    confidence = min(max_score + (len(factors) - 1) * 0.1, 0.95)
    return max_level, round(confidence, 2), sorted(factors)