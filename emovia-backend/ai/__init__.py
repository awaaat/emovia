"""
ai/__init__.py

Silent AI Intelligence Layer.
Provides AI-powered text analysis, risk assessment, summarization,
priority routing, and async processing.

Exports:
    - __version__: current version string
    - celery_app: Celery application instance (for auto-discovery)
    - get_pipeline_result: convenience function to run the full triage
    - supported_models: list of Django models exposed by this package
"""

from __future__ import annotations

__version__ = "1.0.0"
__all__ = [
    "celery_app",
    "__version__",
    "get_pipeline_result",
    "supported_models",
]

# ------------------------------------------------------------------
# Celery app (must be loaded early for shared_task decorators)
# ------------------------------------------------------------------
# This import triggers celery.py's app creation, which Django needs
# at startup to discover tasks.
try:
    from .celery import app as celery_app
except ImportError:
    # Graceful fallback if Celery is not configured (e.g., in test env)
    celery_app = None

# ------------------------------------------------------------------
# Convenience function for direct pipeline execution (sync)
# ------------------------------------------------------------------
def get_pipeline_result(user, transcript: str, config: dict = None) -> dict:
    """
    Run the full triage pipeline and return the result as a dict.
    This is a synchronous wrapper for non‑Django contexts (scripts, tests, shells).

    Args:
        user: Django User instance (or None)
        transcript: raw text to analyze
        config: optional config dict for the pipeline

    Returns:
        dict as produced by TriagePipeline.run()
    """
    from .services.triage_pipeline import TriagePipeline
    pipeline = TriagePipeline(config=config)
    result = pipeline.run(user, transcript)
    return result.to_dict()

# ------------------------------------------------------------------
# Expose models for introspection (optional)
# ------------------------------------------------------------------
def supported_models() -> list[str]:
    """Return list of model names provided by the ai app."""
    return [
        "AIProcessingTask",
        "AIEmotionDetection",
        "AIIntentDetection",
        "AIRiskFlag",
        "AITopicTag",
        "AIPeerContextSummary",
        "AISessionSummary",
        "AIMatchingInsight",
        "AIModerationSignal",
        "AsyncTaskLog",
        "DeadLetterLog",
        "TriageRequestLog",
    ]