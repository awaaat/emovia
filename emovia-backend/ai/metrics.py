"""
ai/metrics.py

Prometheus metrics for the AI triage system.

Metrics exposed:
    - triage_requests_total (counter): by endpoint, status, user_tier
    - triage_request_duration_seconds (histogram): request processing time
    - triage_pipeline_stage_duration_seconds (histogram): per pipeline stage
    - triage_risk_level_total (counter): by risk_level (low, medium, high, critical)
    - triage_rate_limit_hits_total (counter): by limit_type (user, ip, async)
    - triage_circuit_breaker_state (gauge): 0=CLOSED, 1=OPEN, 2=HALF_OPEN, by circuit_name
    - triage_task_queue_length (gauge): Celery queue length (if celery available)
    - triage_async_task_duration_seconds (histogram): async task processing time
    - triage_webhook_delivery_total (counter): by status (success, failure)
    - triage_db_query_duration_seconds (histogram): optional, for DB performance
    - triage_cache_hit_ratio (gauge): Redis cache hit ratio

Features:
    - Thread‑safe (Prometheus client handles threading)
    - Async‑safe (decorators for async functions)
    - Auto‑registration with Django's Prometheus endpoint
    - Configurable via settings (enable/disable, custom buckets)
    - Graceful degradation if prometheus_client not installed
    - Helper decorators @track_request, @track_pipeline_stage

Usage:
    from ai.metrics import track_request, track_risk_level, metrics_registry
    @track_request("analyze")
    def my_view(request):
        ...
        track_risk_level("high")
"""

import asyncio
import functools
import logging
import time
from typing import Optional, Dict, Any, Callable, List
from contextlib import asynccontextmanager

from django.conf import settings

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Check if prometheus_client is available
# ------------------------------------------------------------------
try:
    from prometheus_client import (
        Counter, Histogram, Gauge, Summary, Info,
        generate_latest, REGISTRY, CollectorRegistry,
        multiprocess, values
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False
    # Create dummy classes for when prometheus is not installed
    class DummyMetric:
        def __init__(self, *args, **kwargs): pass
        def labels(self, *args, **kwargs): return self
        def inc(self, *args, **kwargs): pass
        def observe(self, *args, **kwargs): pass
        def set(self, *args, **kwargs): pass
        def time(self): return self
        def __enter__(self): return self
        def __exit__(self, *args): pass
    Counter = DummyMetric
    Histogram = DummyMetric
    Gauge = DummyMetric
    Summary = DummyMetric
    Info = DummyMetric
    generate_latest = lambda: b""
    REGISTRY = None

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------
METRICS_ENABLED = getattr(settings, "PROMETHEUS_METRICS_ENABLED", True)
METRICS_NAMESPACE = getattr(settings, "PROMETHEUS_NAMESPACE", "triage")
METRICS_BUCKETS = getattr(
    settings,
    "PROMETHEUS_HISTOGRAM_BUCKETS",
    (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60)
)
METRICS_LABEL_PRESETS = getattr(settings, "METRICS_LABEL_PRESETS", {
    "user_tiers": ["free", "premium", "enterprise", "unknown"],
    "risk_levels": ["low", "medium", "high", "critical", "none"],
    "endpoints": ["analyze", "status", "health"],
    "pipeline_stages": ["text_analysis", "summarization", "risk_assessment", "priority_routing", "total"],
    "circuit_names": ["triage_pipeline", "ai_services"],
    "limit_types": ["user_minute", "user_hour", "ip_minute", "async_hour", "user_async"],
    "webhook_statuses": ["success", "failure", "retry"],
    "task_names": ["triage_pipeline", "webhook_delivery", "cleanup"],
})

# ------------------------------------------------------------------
# Helper: Only create metrics if enabled and prometheus is available
# ------------------------------------------------------------------
def _should_create() -> bool:
    return METRICS_ENABLED and PROMETHEUS_AVAILABLE

# ------------------------------------------------------------------
# Metrics definitions
# ------------------------------------------------------------------
class Metrics:
    """Singleton container for all Prometheus metrics."""
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init_metrics()
        return cls._instance

    def _init_metrics(self):
        if not _should_create():
            self._enabled = False
            return
        self._enabled = True

        # Counter: total requests
        self.requests_total = Counter(
            f"{METRICS_NAMESPACE}_requests_total",
            "Total number of requests to triage endpoints",
            labelnames=["endpoint", "status", "user_tier"],
            namespace=METRICS_NAMESPACE
        )

        # Histogram: request duration
        self.request_duration = Histogram(
            f"{METRICS_NAMESPACE}_request_duration_seconds",
            "Request processing time in seconds",
            labelnames=["endpoint", "status"],
            buckets=METRICS_BUCKETS,
            namespace=METRICS_NAMESPACE
        )

        # Histogram: pipeline stage duration
        self.pipeline_stage_duration = Histogram(
            f"{METRICS_NAMESPACE}_pipeline_stage_duration_seconds",
            "Duration of each pipeline stage",
            labelnames=["stage"],
            buckets=METRICS_BUCKETS,
            namespace=METRICS_NAMESPACE
        )

        # Counter: risk levels detected
        self.risk_level_total = Counter(
            f"{METRICS_NAMESPACE}_risk_level_total",
            "Count of risk assessments by level",
            labelnames=["risk_level"],
            namespace=METRICS_NAMESPACE
        )

        # Counter: rate limit hits
        self.rate_limit_hits = Counter(
            f"{METRICS_NAMESPACE}_rate_limit_hits_total",
            "Number of rate limit rejections",
            labelnames=["limit_type"],
            namespace=METRICS_NAMESPACE
        )

        # Gauge: circuit breaker state
        self.circuit_breaker_state = Gauge(
            f"{METRICS_NAMESPACE}_circuit_breaker_state",
            "Circuit breaker state (0=CLOSED, 1=OPEN, 2=HALF_OPEN)",
            labelnames=["circuit_name"],
            namespace=METRICS_NAMESPACE
        )

        # Gauge: task queue length
        self.task_queue_length = Gauge(
            f"{METRICS_NAMESPACE}_task_queue_length",
            "Number of pending async tasks",
            labelnames=["queue_name"],
            namespace=METRICS_NAMESPACE
        )

        # Histogram: async task duration
        self.async_task_duration = Histogram(
            f"{METRICS_NAMESPACE}_async_task_duration_seconds",
            "Duration of background Celery tasks",
            labelnames=["task_name", "status"],
            buckets=METRICS_BUCKETS,
            namespace=METRICS_NAMESPACE
        )

        # Counter: webhook deliveries
        self.webhook_delivery_total = Counter(
            f"{METRICS_NAMESPACE}_webhook_delivery_total",
            "Webhook delivery attempts",
            labelnames=["status"],
            namespace=METRICS_NAMESPACE
        )

        # Histogram: DB query duration
        self.db_query_duration = Histogram(
            f"{METRICS_NAMESPACE}_db_query_duration_seconds",
            "Database query execution time",
            labelnames=["query_name"],
            buckets=METRICS_BUCKETS,
            namespace=METRICS_NAMESPACE
        )

        # Gauge: cache hit ratio
        self.cache_hit_ratio = Gauge(
            f"{METRICS_NAMESPACE}_cache_hit_ratio",
            "Current cache hit ratio (0-100)",
            labelnames=["cache_name"],
            namespace=METRICS_NAMESPACE
        )

        # Info: version info
        self.version_info = Info(
            f"{METRICS_NAMESPACE}_version",
            "Version information",
            namespace=METRICS_NAMESPACE
        )
        # Set version if available
        try:
            from ai import __version__
            self.version_info.info({"version": __version__})
        except ImportError:
            self.version_info.info({"version": "unknown"})

    def enabled(self) -> bool:
        return self._enabled

# ------------------------------------------------------------------
# Singleton accessor
# ------------------------------------------------------------------
_metrics = None

def get_metrics() -> Metrics:
    global _metrics
    if _metrics is None:
        _metrics = Metrics()
    return _metrics

# ------------------------------------------------------------------
# Convenience functions (sync)
# ------------------------------------------------------------------
def track_request(endpoint: str, status: str, user_tier: str = "unknown", duration: Optional[float] = None):
    """Record a request metric."""
    m = get_metrics()
    if not m.enabled():
        return
    m.requests_total.labels(endpoint=endpoint, status=status, user_tier=user_tier).inc()
    if duration is not None:
        m.request_duration.labels(endpoint=endpoint, status=status).observe(duration)

def track_pipeline_stage(stage: str, duration: float):
    """Record pipeline stage duration."""
    m = get_metrics()
    if not m.enabled():
        return
    m.pipeline_stage_duration.labels(stage=stage).observe(duration)

def track_risk_level(risk_level: str):
    """Record detected risk level."""
    m = get_metrics()
    if not m.enabled():
        return
    m.risk_level_total.labels(risk_level=risk_level).inc()

def track_rate_limit_hit(limit_type: str):
    """Record a rate limit rejection."""
    m = get_metrics()
    if not m.enabled():
        return
    m.rate_limit_hits.labels(limit_type=limit_type).inc()

def track_circuit_breaker_state(circuit_name: str, state: str):
    """
    Update circuit breaker gauge.
    state: 'CLOSED' -> 0, 'OPEN' -> 1, 'HALF_OPEN' -> 2
    """
    m = get_metrics()
    if not m.enabled():
        return
    state_map = {"CLOSED": 0, "OPEN": 1, "HALF_OPEN": 2}
    value = state_map.get(state.upper(), 0)
    m.circuit_breaker_state.labels(circuit_name=circuit_name).set(value)

def track_task_queue_length(queue_name: str, length: int):
    """Set task queue length gauge."""
    m = get_metrics()
    if not m.enabled():
        return
    m.task_queue_length.labels(queue_name=queue_name).set(length)

def track_async_task(task_name: str, duration: float, status: str = "success"):
    """Record async task duration and status."""
    m = get_metrics()
    if not m.enabled():
        return
    m.async_task_duration.labels(task_name=task_name, status=status).observe(duration)

def track_webhook(status: str):
    """Record webhook delivery attempt."""
    m = get_metrics()
    if not m.enabled():
        return
    m.webhook_delivery_total.labels(status=status).inc()

def track_db_query(query_name: str, duration: float):
    """Record database query duration."""
    m = get_metrics()
    if not m.enabled():
        return
    m.db_query_duration.labels(query_name=query_name).observe(duration)

def track_cache_hit_ratio(cache_name: str, ratio: float):
    """Set cache hit ratio (0-100)."""
    m = get_metrics()
    if not m.enabled():
        return
    m.cache_hit_ratio.labels(cache_name=cache_name).set(ratio)

# ------------------------------------------------------------------
# Decorators (sync)
# ------------------------------------------------------------------
def track_request_decorator(endpoint: str, user_tier_key: str = "tier"):
    """
    Decorator to automatically track request duration and count.
    Expects request object as first argument or kwarg with user.tier.
    Usage:
        @track_request_decorator("analyze")
        def my_view(request, ...):
            ...
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            start = time.time()
            status = "success"
            user_tier = "unknown"
            try:
                # Try to extract user tier from request
                for arg in args:
                    if hasattr(arg, "user") and hasattr(arg.user, "tier"):
                        user_tier = arg.user.tier
                        break
                result = func(*args, **kwargs)
                # Determine status from result if possible
                if hasattr(result, "status_code"):
                    status = str(result.status_code)
                return result
            except Exception as e:
                status = "error"
                raise
            finally:
                duration = time.time() - start
                track_request(endpoint, status, user_tier, duration)
        return wrapper
    return decorator

def track_pipeline(func):
    """Decorator for pipeline service methods to track stage durations."""
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        stage = getattr(self, "__class__.__name__", "pipeline")
        start = time.time()
        try:
            result = func(self, *args, **kwargs)
            return result
        finally:
            duration = time.time() - start
            track_pipeline_stage(stage, duration)
    return wrapper

# ------------------------------------------------------------------
# Async decorators
# ------------------------------------------------------------------
def async_track_request(endpoint: str, user_tier_key: str = "tier"):
    """Async decorator for request tracking."""
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            start = time.time()
            status = "success"
            user_tier = "unknown"
            try:
                for arg in args:
                    if hasattr(arg, "user") and hasattr(arg.user, "tier"):
                        user_tier = arg.user.tier
                        break
                result = await func(*args, **kwargs)
                if hasattr(result, "status_code"):
                    status = str(result.status_code)
                return result
            except Exception as e:
                status = "error"
                raise
            finally:
                duration = time.time() - start
                # track_request is sync; run in thread pool (or just call, as it's cheap)
                track_request(endpoint, status, user_tier, duration)
        return wrapper
    return decorator

@asynccontextmanager
async def async_track_pipeline_stage(stage: str):
    """Async context manager to track pipeline stage duration."""
    start = time.time()
    try:
        yield
    finally:
        duration = time.time() - start
        track_pipeline_stage(stage, duration)

# ------------------------------------------------------------------
# Manual metric gathering (for background tasks)
# ------------------------------------------------------------------
def update_circuit_breaker_metrics():
    """Periodically called to sync circuit breaker states to Prometheus."""
    from ai.circuit_breaker import CircuitBreaker
    # This would need to know all circuit breaker instances; for simplicity,
    # we assume they are registered or we can use a registry pattern.
    # Placeholder – implement if you have a registry.
    pass

def update_task_queue_metrics():
    """Update Celery queue length metrics."""
    try:
        from celery import current_app
        inspect = current_app.control.inspect()
        stats = inspect.stats()
        if stats:
            # Rough estimate: sum of active + reserved + scheduled?
            # For production, you might use flower or redis length.
            # Simpler: get queue length from Redis if using Redis broker.
            from ai.redis_client import get_redis_client
            redis = get_redis_client()
            # Example: for Celery with Redis broker, queue keys: celery
            queue_length = redis.llen("celery") if redis else 0
            track_task_queue_length("celery", queue_length)
    except Exception as e:
        logger.warning(f"Failed to update task queue metrics: {e}")

# ------------------------------------------------------------------
# Export metrics endpoint (for Django view)
# ------------------------------------------------------------------
def export_metrics() -> bytes:
    """Return Prometheus metrics in text format."""
    if not PROMETHEUS_AVAILABLE or not METRICS_ENABLED:
        return b"# Metrics disabled\n"
    return generate_latest(REGISTRY)

# ------------------------------------------------------------------
# Middleware for automatic request tracking (Django)
# ------------------------------------------------------------------
class PrometheusMiddleware:
    """
    Django middleware to automatically track all requests.
    Add to MIDDLEWARE in settings.py
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.time()
        endpoint = request.resolver_match.url_name if request.resolver_match else "unknown"
        user_tier = getattr(request.user, "tier", "unknown") if hasattr(request, "user") else "anonymous"
        response = self.get_response(request)
        duration = time.time() - start
        track_request(endpoint, str(response.status_code), user_tier, duration)
        return response