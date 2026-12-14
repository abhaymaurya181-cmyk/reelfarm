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


def stat(title, expr, x, y, unit="none", desc="", w=4):
    return {"type": "stat", "title": title, "description": desc,
            "gridPos": {"x": x, "y": y, "w": w, "h": 4},
            "targets": [q(expr, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "decimals": 0,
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

panels.append({
    "type": "table", "title": "Recent jobs (traces)",
    "description": "One trace per job: POST /jobs -> a branch per frame -> worker -> database. Click a trace ID.",
    "gridPos": {"x": 0, "y": 36, "w": 24, "h": 8},
    "datasource": {"type": "tempo", "uid": "tempo"},
    "targets": [{"refId": "A", "datasource": {"type": "tempo", "uid": "tempo"}, "queryType": "traceql",
                 "query": '{resource.service.name="reelfarm-api" && name="POST /jobs"}', "limit": 20}],
})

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
