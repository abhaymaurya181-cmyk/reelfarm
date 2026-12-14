"""Prometheus metrics for the API, served at /metrics.

No job IDs in labels: every label value is a new time series, and job IDs
grow without limit. Per-job detail lives in Postgres.
"""

from prometheus_client import Counter, Histogram

JOBS = Counter("reelfarm_jobs_submitted_total", "Jobs accepted by POST /jobs")
FRAMES = Counter("reelfarm_frames_submitted_total", "Frames put on the queue")
EVENTS = Counter("reelfarm_events_recorded_total", "Worker events written to Postgres", ["type"])
RETRIES = Counter("reelfarm_frame_retries_total", "Deliveries after the first one (crash, spot kill, error)")
WASTED = Counter(
    "reelfarm_wasted_render_seconds_total",
    "Render seconds whose result was thrown away (duplicate done, failed attempt). "
    "Work lost in a crash is not counted: a dead worker reports nothing.",
)
EVENT_LAG = Histogram(
    "reelfarm_event_lag_seconds", "Time from a worker event to its database commit",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 120),
)
