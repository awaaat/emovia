"""
ai/services/triage_pipeline.py

Orchestrates the entire AI triage pipeline:

1. Text Analysis (emotions, intents)
2. Summarization (peer context, session summary)
3. Risk Assessment (risk level, confidence, triggers)
4. Priority Routing (queue, wait time, escalation)

Features:
- Sequential execution with graceful degradation (if one service fails, others continue)
- Configurable service skipping (e.g., disable summarization for performance)
- Timing and logging for each step
- Caching of results (optional, Redis-backed)
- Unified output schema for the whole pipeline
- Full error handling – no crash, always returns a usable response

Usage:
    pipeline = TriagePipeline()
    result = pipeline.run(user, transcript)
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field, asdict
from datetime import datetime

from django.conf import settings
from django.contrib.auth import get_user_model

from ai.services.text_analysis import TextAnalyzer
from ai.services.summarization import SummarizationEngine
from ai.services.risk_assessment import RiskAssessor
from ai.services.priority_router import PriorityRouter

User = get_user_model()
logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Configuration (can be overridden in Django settings)
# ------------------------------------------------------------------
DEFAULT_PIPELINE_CONFIG = {
    "enable_text_analysis": True,
    "enable_summarization": True,
    "enable_risk_assessment": True,
    "enable_priority_routing": True,
    "cache_results": False,           # Set to True to enable caching
    "cache_ttl_seconds": 300,         # 5 minutes
    "log_timings": True,
    "fail_gracefully": True,          # If True, continue pipeline on service failure
}


@dataclass
class PipelineResult:
    """Unified output from the entire triage pipeline."""
    # Input metadata
    user_id: Optional[int]
    transcript_length: int
    timestamp: str
    
    # Results from each service (may be None if disabled or failed)
    text_analysis: Optional[Dict[str, Any]] = None
    summarization: Optional[Dict[str, Any]] = None      # {peer_context, session_summary}
    risk_assessment: Optional[Dict[str, Any]] = None
    priority_routing: Optional[Dict[str, Any]] = None
    
    # Pipeline metadata
    errors: List[Dict[str, str]] = field(default_factory=list)
    timings: Dict[str, float] = field(default_factory=dict)
    success: bool = True   # Overall success (all critical services succeeded)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)


class TriagePipeline:
    """
    Orchestrator for the AI triage services.
    """
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        Initialize the pipeline with optional configuration overrides.
        """
        self.config = {**DEFAULT_PIPELINE_CONFIG, **(config or {})}
        if hasattr(settings, 'TRIAGE_PIPELINE_CONFIG'):
            self.config.update(settings.TRIAGE_PIPELINE_CONFIG)
        
        # Initialize service instances (stateless, safe to reuse)
        self.text_analyzer = TextAnalyzer() if self.config["enable_text_analysis"] else None
        self.summarizer = SummarizationEngine() if self.config["enable_summarization"] else None
        self.risk_assessor = RiskAssessor() if self.config["enable_risk_assessment"] else None
        self.priority_router = PriorityRouter() if self.config["enable_priority_routing"] else None
        
        # Simple in-memory cache (for production, replace with Redis)
        self._cache = {} if self.config["cache_results"] else None
    
    def run(
        self,
        user: Optional[User],
        transcript: str,
        force_refresh: bool = False,
    ) -> PipelineResult:
        """
        Execute the full triage pipeline.
        
        Args:
            user: Django user (may be None or soft-deleted)
            transcript: raw session text
            force_refresh: ignore cache and recompute
            
        Returns:
            PipelineResult with all outputs and metadata
        """
        start_total = time.time()
        result = PipelineResult(
            user_id=user.id if user and user.is_authenticated else None,
            transcript_length=len(transcript),
            timestamp=datetime.utcnow().isoformat(),
        )
        
        # Check cache
        cache_key = None
        if self._cache and not force_refresh and user and transcript:
            cache_key = f"triage:{user.id}:{hash(transcript)}"
            cached = self._cache.get(cache_key)
            if cached:
                logger.info(f"Pipeline cache hit for user {user.id}")
                return cached
        
        # Execute each stage
        text_analysis_result = self._run_stage(
            "text_analysis",
            lambda: self.text_analyzer.analyze(transcript) if self.text_analyzer else None,
            result,
            critical=not self.config["fail_gracefully"]
        )
        result.text_analysis = text_analysis_result
        
        # Summarization (needs text_analysis results)
        if self.summarizer and self.config["enable_summarization"]:
            emotions = text_analysis_result.get('emotions') if text_analysis_result else None
            intents = text_analysis_result.get('intents') if text_analysis_result else None
            
            def _summarize():
                peer_ctx = self.summarizer.generate_peer_context(
                    user=user,
                    text=transcript,
                    emotions=emotions,
                    intents=intents,
                )
                session_summary = self.summarizer.generate_session_summary(
                    text=transcript,
                    emotions=emotions,
                    intents=intents,
                )
                return {
                    "peer_context_summary": peer_ctx,
                    "session_bullet_points": session_summary,
                }
            
            summarization_result = self._run_stage(
                "summarization",
                _summarize,
                result,
                critical=False
            )
            result.summarization = summarization_result
        
        # Risk Assessment (needs text and signals)
        if self.risk_assessor and self.config["enable_risk_assessment"]:
            emotions = text_analysis_result.get('emotions') if text_analysis_result else None
            intents = text_analysis_result.get('intents') if text_analysis_result else None
            
            def _assess_risk():
                return self.risk_assessor.assess(
                    text=transcript,
                    emotions=emotions,
                    intents=intents,
                )
            
            risk_result = self._run_stage(
                "risk_assessment",
                _assess_risk,
                result,
                critical=True   # risk assessment is critical for triage
            )
            result.risk_assessment = risk_result
        
        # Priority Routing (needs risk and text_analysis)
        if self.priority_router and self.config["enable_priority_routing"]:
            def _route():
                return self.priority_router.route(
                    risk_assessment=result.risk_assessment,
                    text_analysis=result.text_analysis,
                    user=user,
                    session_transcript=transcript,
                )
            
            routing_result = self._run_stage(
                "priority_routing",
                _route,
                result,
                critical=True
            )
            result.priority_routing = routing_result
        
        # Overall success: critical services succeeded
        result.success = (
            (not self.config["enable_risk_assessment"] or result.risk_assessment is not None) and
            (not self.config["enable_priority_routing"] or result.priority_routing is not None)
        )
        
        # Total timing
        result.timings["total_seconds"] = time.time() - start_total
        
        # Store in cache
        if self._cache and cache_key:
            self._cache[cache_key] = result
            # Simple TTL eviction would need a background thread; for demo we ignore.
        
        return result
    
    def _run_stage(
        self,
        stage_name: str,
        func: Callable,
        result: PipelineResult,
        critical: bool = False,
    ) -> Optional[Dict]:
        """
        Execute a pipeline stage with timing and error handling.
        
        Args:
            stage_name: name for logging
            func: callable that returns the stage result
            result: PipelineResult to update with errors/timings
            critical: if True and stage fails, mark overall pipeline as failed
        
        Returns:
            Stage result dict or None on failure
        """
        start = time.time()
        try:
            output = func()
            duration = time.time() - start
            if self.config["log_timings"]:
                logger.info(f"Pipeline stage '{stage_name}' completed in {duration:.3f}s")
            result.timings[f"{stage_name}_seconds"] = duration
            return output
        except Exception as e:
            duration = time.time() - start
            error_msg = f"Stage '{stage_name}' failed after {duration:.3f}s: {str(e)}"
            logger.error(error_msg, exc_info=True)
            result.errors.append({
                "stage": stage_name,
                "error": str(e),
                "critical": critical,
            })
            result.timings[f"{stage_name}_seconds"] = duration
            if critical:
                result.success = False
            return None
    
    def clear_cache(self, user_id: Optional[int] = None):
        """Clear cache for a specific user or all."""
        if not self._cache:
            return
        if user_id is None:
            self._cache.clear()
            logger.info("Cleared entire pipeline cache")
        else:
            keys_to_delete = [k for k in self._cache if f":{user_id}:" in k]
            for k in keys_to_delete:
                del self._cache[k]
            logger.info(f"Cleared cache for user {user_id}, {len(keys_to_delete)} entries")


# ------------------------------------------------------------------
# Convenience function for one-off calls
# ------------------------------------------------------------------
def run_triage_pipeline(
    user: Optional[User],
    transcript: str,
    config: Optional[Dict] = None,
) -> Dict[str, Any]:
    """
    One‑off execution of the triage pipeline returning a dict.
    Useful for views or background tasks.
    """
    pipeline = TriagePipeline(config=config)
    result = pipeline.run(user, transcript)
    return result.to_dict()