# 0006: Metrics and dashboard

- **Status:** accepted
- **Date:** 2026-12-14

## Context

We can see a job only through `make watch` and the API. Phase 5 adds metrics
and one Grafana dashboard: queue depth, workers, frames/min, render time,
retries, wasted seconds and idle workers. Traces are Phase 5b.

## Decisions

### kube-prometheus-stack
Chart `kube-prometheus-stack` 96.2.1: Prometheus Operator, Prometheus,
Grafana, kube-state-metrics, node-exporter. Scrape targets are CRDs
(`ServiceMonitor`, `PodMonitor`), like Kyverno policies: you declare what to
watch, the operator writes the Prometheus config.
- Alertmanager off for now. Retention 2 days on a 5 Gi disk, 15 s scrapes.
  Everything except node-exporter runs on the on-demand node.
- *Rejected:* VictoriaMetrics + Grafana (lighter, but less common, and we would
  wire Kubernetes metrics ourselves); Grafana Cloud (not local, needs an account).

### Our metrics with `prometheus_client`
API and worker each expose `/metrics`. Same model as the Docker or K8s
`/metrics` endpoints you already know.
- *Rejected for now:* OpenTelemetry metrics SDK + Collector. One SDK for
  metrics and traces is attractive, but it adds a component for the same charts.
  Phase 5b brings in the Collector for traces; metrics can move then if useful.

### Where each number comes from
| Number | Source |
|---|---|
| frames waiting / in flight | NATS chart's `prometheus-nats-exporter` sidecar |
| worker replicas wanted / ready | kube-state-metrics |
| worker CPU used vs requested | cAdvisor (built into the kubelet) |
| frames done/failed, render seconds, busy workers | worker `/metrics` |
| jobs submitted, events recorded, retries, wasted seconds | API `/metrics` |

### No job IDs in labels
Each label value makes a new time series. Job IDs grow without limit, so
they would slowly kill Prometheus. Labels stay small (`node`, `status`,
`type`); per-job detail stays in Postgres and the API.

### Dashboard as code
The dashboard JSON lives in `infra/k8s/monitoring/`. A ConfigMap with the label
`grafana_dashboard: "1"` is picked up by Grafana's sidecar. Like a Kyverno policy
in git: reviewed and versioned, never edited by hand in the UI.
