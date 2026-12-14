# 0007: Traces with OpenTelemetry and Tempo

- **Status:** accepted
- **Date:** 2026-12-14

## Context

Metrics (Phase 5) show *how much*: frames per minute, render time, retries. They
cannot show *one* job: which frame waited, which one was retried, where the
time went. Phase 5b adds a trace per job.

## Decisions

### Grafana Tempo, single binary
Chart `grafana-community/tempo` 3.2.2 (Tempo 3.1.2). The old `grafana/tempo`
chart is deprecated. Local disk, 24 h, on the on-demand node.
- Traces open inside the Grafana we already run: one UI.
- **Exemplars:** the render-time histogram carries a `trace_id` per sample, so a
  slow point on the chart links to that frame's trace.
- *Rejected:* Jaeger v2 (simple, good UI, but a second UI and no
  metric → trace link); SigNoz (needs ClickHouse, duplicates what we have).

### SDK → OpenTelemetry Collector → Tempo
Chart `open-telemetry/opentelemetry-collector` 0.184.3, image
`opentelemetry-collector-k8s`. The Collector batches spans and adds pod/node
attributes (`k8sattributes`). Apps only know "send OTLP to the Collector";
on GKE only the Collector's exporter changes.
- *Rejected:* SDK straight to Tempo (every app tied to the backend).

### SDK with library instrumentation + our own spans
- Library instrumentation: FastAPI, SQLAlchemy, botocore (S3).
- No OTel instrumentation exists for `nats-py`, so we propagate by hand: the
  publisher `inject()`s W3C `traceparent` into NATS message headers; the worker
  and the API recorder `extract()` it. Same idea as HTTP headers.
- Own spans: `nats.publish`, `frame` (one per delivery), `scene.fetch`,
  `blender.render`, `s3.upload`, `event.record`.
- OTLP over HTTP, not gRPC: no `grpcio` wheel (large) in the images.
- *Rejected:* OTel Operator auto-injection (an `Instrumentation` CRD that
  patches pods). Another operator, and it cannot do NATS anyway.

### One trace per job
`POST /jobs` is the root; each frame's publish is a child; each delivery to a
worker is a child of that publish. The waterfall shows the fan-out, the
queue wait (gap between publish and the worker span) and every retry as its
own span. A 1000-frame job is ~6000 spans, fine for Tempo.
- *Rejected:* a trace per frame linked to the job (tidy, but you never see the
  job as a whole).

### Small calls
- 100% sampling locally; parent-based ratio on GKE (Phase 8).
- Worker JSON logs carry `trace_id`, so a log line leads to its trace.
- Prometheus runs with `exemplar-storage` enabled.
