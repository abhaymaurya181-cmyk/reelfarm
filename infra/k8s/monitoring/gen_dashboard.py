"""Generate the ReelFarm Grafana dashboard (dashboard as code).

  python3 infra/k8s/monitoring/gen_dashboard.py

Writes dashboard-reelfarm.yaml: a ConfigMap that Grafana's sidecar loads
because of the `grafana_dashboard: "1"` label. Edit this file, not the JSON.
"""

import json
from pathlib import Path

NS = 'namespace="reelfarm"'
CONSUMER = 'stream_name="FRAMES", consumer_name="workers"'


def q(expr: str, legend: str = "", instant: bool = False, exemplar: bool = False) -> dict:
    return {"expr": expr, "legendFormat": legend, "refId": legend or "A", "exemplar": exemplar,
            "datasource": {"type": "prometheus", "uid": "prometheus"}, "instant": instant}


def stat(title, expr, x, y, unit="none", desc="", w=4, decimals=0):
    return {"type": "stat", "title": title, "description": desc,
            "gridPos": {"x": x, "y": y, "w": w, "h": 4},
            "targets": [q(expr, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "decimals": decimals,
                                         "color": {"mode": "thresholds"},
                                         "thresholds": {"mode": "absolute", "steps": [{"color": "blue", "value": None}]}}},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "none"}}


def ts(title, targets, x, y, unit="none", desc="", stack=False, w=12):
    return {"type": "timeseries", "title": title, "description": desc,
            "gridPos": {"x": x, "y": y, "w": w, "h": 8},
            "targets": targets,
            "fieldConfig": {"defaults": {"unit": unit, "min": 0,
                                         "custom": {"fillOpacity": 15, "lineWidth": 2, "showPoints": "never",
                                                    "stacking": {"mode": "normal" if stack else "none"}}}},
            "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}}


WAITING = f"max(nats_consumer_num_pending{{{CONSUMER}}})"
IN_FLIGHT = f"max(nats_consumer_num_ack_pending{{{CONSUMER}}})"
WANTED = f'max(kube_deployment_spec_replicas{{{NS}, deployment="worker"}})'
READY = f'max(kube_deployment_status_replicas_ready{{{NS}, deployment="worker"}})'
BUSY = "sum(reelfarm_worker_busy)"
DONE_RATE = 'sum by (node) (rate(reelfarm_worker_frames_total{status="done"}[1m])) * 60'

panels = [
    stat("Frames waiting", WAITING, 0, 0, desc="In the queue, not taken by any worker yet"),
    stat("Frames rendering", IN_FLIGHT, 4, 0, desc="Taken by a worker, not acked yet"),
    stat("Workers ready", f"{READY} or vector(0)", 8, 0, desc="KEDA decides how many; 0 when idle"),
    stat("Frames done (1h)", 'sum(increase(reelfarm_events_recorded_total{type="done"}[1h]))', 12, 0,
         desc="From the API (long-lived). Worker counters die with their pods, so they undercount."),
    stat("Retries (1h)", "sum(increase(reelfarm_frame_retries_total[1h]))", 16, 0,
         desc="Deliveries after the first: crashes, spot kills, errors"),
    stat("Wasted render (1h)", "sum(increase(reelfarm_wasted_render_seconds_total[1h]))", 20, 0, unit="s",
         desc="Rendered twice or failed. Work lost in a crash is not included (a dead worker reports nothing)."),

    ts("Queue", [q(WAITING, "waiting"), q(IN_FLIGHT, "rendering")], 0, 4, stack=True,
       desc="FRAMES stream, consumer 'workers' (prometheus-nats-exporter)"),
    ts("Workers", [q(WANTED, "wanted (KEDA)"), q(READY, "ready"), q(BUSY, "busy"),
                   q(f"clamp_min(({READY}) - ({BUSY}), 0)", "idle")], 12, 4,
       desc="Idle = ready but waiting for work. Should be 0 except while draining."),

    ts("Frames per minute, by node", [q(DONE_RATE, "{{node}}")], 0, 12, stack=True,
       desc="Finished frames per minute from worker metrics"),
    ts("Render time per frame", [
        q("histogram_quantile(0.5, sum by (le) (rate(reelfarm_worker_render_seconds_bucket[2m])))", "p50"),
        q("histogram_quantile(0.95, sum by (le) (rate(reelfarm_worker_render_seconds_bucket[2m])))", "p95",
          exemplar=True),
    ], 12, 12, unit="s", desc="Render + upload. Grows when workers share CPU. "
                              "Dots are exemplars: click one to open that frame's trace."),

    ts("Worker CPU: used vs requested", [
        q(f'sum(rate(container_cpu_usage_seconds_total{{{NS}, container="worker"}}[1m]))', "used"),
        q(f'sum(kube_pod_container_resource_requests{{{NS}, container="worker", resource="cpu"}})', "requested"),
    ], 0, 20, unit="none", desc="Cores. The gap is paid for but not used (Phase 6 prices it)."),
    ts("Retries, failures and wasted render", [
        q("sum(rate(reelfarm_frame_retries_total[1m])) * 60", "retries / min"),
        q('(sum(rate(reelfarm_worker_frames_total{status="failed"}[1m])) * 60) or vector(0)', "failed attempts / min"),
        q("sum(rate(reelfarm_wasted_render_seconds_total[1m])) * 60", "wasted render s / min"),
    ], 12, 20),

    ts("API: event lag (worker event → database)", [
        q("histogram_quantile(0.95, sum by (le) (rate(reelfarm_event_lag_seconds_bucket[2m])))", "p95"),
    ], 0, 28, unit="s", desc="Jumps after an API restart while it catches up from the EVENTS stream"),
    ts("API: jobs and frames submitted", [
        q("sum(increase(reelfarm_jobs_submitted_total[5m]))", "jobs / 5 min"),
        q("sum(increase(reelfarm_frames_submitted_total[5m]))", "frames / 5 min"),
    ], 12, 28),
]

# Phase 6: cost and carbon (model and formulas: docs/METHODOLOGY.md)
W = "24h"
COST = f"sum(increase(reelfarm_cost_usd_total[{W}]))"
ON_DEMAND = f"sum(increase(reelfarm_on_demand_cost_usd_total[{W}]))"
CO2 = f"sum(increase(reelfarm_co2_grams_total[{W}]))"
FRAMES_DONE = f'sum(increase(reelfarm_events_recorded_total{{type="done"}}[{W}]))'
panels += [
    stat("Cost (24h)", COST, 0, 36, unit="currencyUSD", decimals=4,
         desc="Reserved CPU + memory x run time x node price. Killed workers are only in /jobs/{id}/cost."),
    stat("Spot savings (24h)", f"100 * (1 - {COST} / {ON_DEMAND})", 4, 36, unit="percent", decimals=0,
         desc="Compared with running the same attempts on on-demand nodes"),
    stat("Wasted cost (24h)", f'sum(increase(reelfarm_cost_usd_total{{result="wasted"}}[{W}])) or vector(0)',
         8, 36, unit="currencyUSD", decimals=4, desc="Duplicate renders and failed attempts"),
    stat("Cost per frame (24h)", f"{COST} / {FRAMES_DONE}", 12, 36, unit="currencyUSD", decimals=5),
    stat("CO2e (24h)", CO2, 16, 36, unit="massg", decimals=2,
         desc="Estimated: energy x grid intensity of asia-south1 (Mumbai)"),
    stat("CO2e per frame (24h)", f"{CO2} / {FRAMES_DONE}", 20, 36, unit="massg", decimals=3),
    ts("Cost per hour, by pool", [
        q('sum by (pool, result) (rate(reelfarm_cost_usd_total[5m])) * 3600', "{{pool}} {{result}}"),
        q("sum(rate(reelfarm_on_demand_cost_usd_total[5m])) * 3600", "if all on-demand"),
    ], 0, 40, unit="currencyUSD", desc="USD per hour while rendering. The gap to the 'if all on-demand' line is the spot saving."),
    ts("CO2e per hour", [
        q("sum by (pool) (rate(reelfarm_co2_grams_total[5m])) * 3600", "{{pool}}"),
    ], 12, 40, unit="massg"),
]

panels.append({
    "type": "table", "title": "Recent jobs (traces)",
    "description": "One trace per job: POST /jobs -> a branch per frame -> worker -> database. Click a trace ID.",
    "gridPos": {"x": 0, "y": 48, "w": 24, "h": 8},
    "datasource": {"type": "tempo", "uid": "tempo"},
    "targets": [{"refId": "A", "datasource": {"type": "tempo", "uid": "tempo"}, "queryType": "traceql",
                 "query": '{resource.service.name="reelfarm-api" && name="POST /jobs"}', "limit": 20}],
})

# Render-time model (ML-3, ADR 0011): is the estimate still right?
ERR = "reelfarm_prediction_abs_error_ratio"
JUDGED = f"sum(increase({ERR}_count[{W}]))"
panels += [
    stat("Model served", "max(reelfarm_predictor_model_version)", 0, 56,
         desc="Version of render-time@champion the predictor is serving. Moves by itself after make train promotes one."),
    stat("Jobs judged (24h)", f"{JUDGED} or vector(0)", 4, 56,
         desc="Finished jobs that had an estimate at submit"),
    stat("Mean error (24h)", f"100 * sum(increase({ERR}_sum[{W}])) / {JUDGED}", 8, 56, unit="percent",
         desc="|actual - predicted| / actual compute seconds, averaged over finished jobs. Training: ~11% per frame."),
    stat("Actual / predicted (24h)",
         f"sum(increase(reelfarm_prediction_actual_over_predicted_sum[{W}])) / {JUDGED}", 12, 56, decimals=2,
         desc="Above 1: jobs take longer than estimated (bias). Watch it drift."),
    stat("Estimates failed (24h)", f'sum(increase(reelfarm_estimates_total{{result="failed"}}[{W}])) or vector(0)',
         16, 56, desc="Predictor down or no champion: jobs still run, without an estimate"),
    stat("Predictor p95 latency", "histogram_quantile(0.95, sum by (le) (rate(reelfarm_predictor_seconds_bucket[5m])))",
         20, 56, unit="s", decimals=3),
    ts("Prediction error per finished job (mean over 30 min windows)", [
        q(f"100 * sum by (model_version) (increase({ERR}_sum[30m])) / sum by (model_version) (increase({ERR}_count[30m]))",
          "model v{{model_version}}"),
    ], 0, 60, unit="percent", w=24,
       desc="Drift shows up here first: new kinds of scenes, a busier farm, or a new Blender. Retrain when it rises."),
]

for i, p in enumerate(panels, start=1):
    p["id"] = i

dashboard = {
    "uid": "reelfarm", "title": "ReelFarm", "tags": ["reelfarm"],
    "timezone": "browser", "refresh": "10s", "schemaVersion": 39,
    "time": {"from": "now-30m", "to": "now"},
    "panels": panels,
}

out = Path(__file__).with_name("dashboard-reelfarm.yaml")
body = json.dumps(dashboard, indent=1)
out.write_text(
    "# Generated by gen_dashboard.py. Do not edit by hand.\n"
    "apiVersion: v1\nkind: ConfigMap\nmetadata:\n"
    "  name: grafana-dashboard-reelfarm\n  namespace: monitoring\n"
    "  labels: { grafana_dashboard: \"1\" }\n"
    "  annotations: { grafana_folder: ReelFarm }\n"
    "data:\n  reelfarm.json: |\n" + "".join(f"    {line}\n" for line in body.splitlines())
)
print(f"wrote {out} ({len(panels)} panels)")
