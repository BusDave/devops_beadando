"""Prometheus metrics. Names follow https://prometheus.io/docs/practices/naming/."""

from prometheus_client import Counter, Gauge, Histogram

# ---- API ------------------------------------------------------------------
HTTP_REQUESTS = Counter(
    "sensorhub_http_requests_total",
    "HTTP requests handled by the API",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "sensorhub_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
EVENTS_INGESTED = Counter(
    "sensorhub_events_ingested_total", "Events accepted by the ingest endpoint"
)
EVENTS_REJECTED = Counter(
    "sensorhub_events_rejected_total", "Events rejected by the ingest endpoint", ["reason"]
)

# ---- Worker ---------------------------------------------------------------
EVENTS_PROCESSED = Counter("sensorhub_events_processed_total", "Events evaluated against the rules")
RULE_MATCHES = Counter(
    "sensorhub_rule_matches_total",
    "Rule evaluations that matched, by outcome",
    ["outcome"],  # fired | suppressed (cooldown)
)
RULE_ERRORS = Counter(
    "sensorhub_rule_errors_total", "Rules that could not be evaluated (bad condition)"
)
DELIVERY_ATTEMPTS = Counter(
    "sensorhub_delivery_attempts_total",
    "Outgoing delivery attempts, by result",
    ["result"],  # success | retry | dead
)
DELIVERY_ATTEMPT_DURATION = Histogram(
    "sensorhub_delivery_attempt_duration_seconds",
    "Duration of a single outgoing HTTP attempt",
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
# SLI: time from event ingestion to successful delivery.
DELIVERY_E2E_LATENCY = Histogram(
    "sensorhub_delivery_e2e_latency_seconds",
    "Time from event received to successful delivery",
    buckets=(0.5, 1, 2, 5, 10, 30, 60, 120, 300, 900),
)
DELIVERY_LEASES_RECLAIMED = Counter(
    "sensorhub_delivery_leases_reclaimed_total",
    "Deliveries taken over after another worker's lease expired (crash recovery)",
)
QUEUE_DEPTH = Gauge("sensorhub_queue_depth", "Items waiting in the queue", ["queue", "status"])
QUEUE_OLDEST_AGE = Gauge(
    "sensorhub_queue_oldest_age_seconds", "Age of the oldest waiting item", ["queue"]
)
WORKER_HEARTBEAT = Gauge(
    "sensorhub_worker_last_loop_timestamp_seconds", "Unix time of the last worker loop"
)

# ---- Build info (lets dashboards show which version is running) -------------
BUILD_INFO = Gauge("sensorhub_build_info", "Running build", ["version", "component"])
