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

# Phase 6: cost and carbon. Labels: pool (spot/on-demand/unknown) and result
# (kept = the frame we used, wasted = a duplicate or failed attempt). Workers
# killed mid-render report nothing, so their cost only appears in /jobs/{id}/cost.
COST = Counter("reelfarm_cost_usd_total", "Compute cost of finished attempts, USD", ["pool", "result"])
ON_DEMAND_COST = Counter("reelfarm_on_demand_cost_usd_total",
                         "What the same attempts would cost on on-demand nodes, USD", ["pool"])
ENERGY = Counter("reelfarm_energy_wh_total", "Estimated energy of finished attempts, Wh", ["pool"])
CO2 = Counter("reelfarm_co2_grams_total", "Estimated CO2e of finished attempts, grams", ["pool"])

# Render-time model in production (ML-3): judged on every finished job that had
# an estimate. Rising error means drift: new kinds of scenes, or a changed farm.
PREDICTION_ERROR = Histogram(
    "reelfarm_prediction_abs_error_ratio",
    "Finished jobs: |actual - predicted| / actual compute seconds",
    ["model_version"], buckets=(0.05, 0.1, 0.15, 0.2, 0.3, 0.5, 1.0, 2.0),
)
PREDICTION_BIAS = Histogram(
    "reelfarm_prediction_actual_over_predicted",
    "Finished jobs: actual / predicted compute seconds (above 1: took longer)",
    ["model_version"], buckets=(0.5, 0.67, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 2.0, 3.0),
)
ESTIMATES = Counter("reelfarm_estimates_total", "Render-time estimates asked of the predictor", ["result"])
