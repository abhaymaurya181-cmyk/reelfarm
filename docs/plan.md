# ReelFarm: Plan

## The problem

Studios render 3D scenes into frames. It takes huge compute. They face three pains:

1. **Wrong-sized farms.** A fixed farm sits idle most of the year but is too
   small at the deadline.
2. **No cost visibility.** Nobody knows what one shot cost to render, or how much
   compute was wasted.
3. **Carbon pressure.** Rendering uses a lot of energy, and studios now have to
   measure it.

## What ReelFarm does

- Accepts a render job: a Blender scene, a frame range, quality settings.
- Splits it into frames and puts them on a queue.
- Scales workers from **zero to N and back to zero** based on queue length.
- Runs workers on cheap **spot** machines. If a machine dies mid-frame, that
  frame goes back on the queue and finishes somewhere else.
- Stores frames in object storage.
- Records per frame: render time, machine type, cost, estimated CO2.
- Shows it all in a dashboard.

## Architecture

```
Next.js dashboard ──► FastAPI "Job API" ──► Postgres (jobs, frames, cost)
                           │ splits job into frames
                           ▼
                    NATS JetStream ──► KEDA watches queue length
                           │                │ scales 0 → N → 0
                           ▼                ▼
                 Blender worker pods (spot nodes)
                           │ PNG frames
                           ▼
              Object storage (SeaweedFS local / GCS)

   Prometheus + Grafana scrape everything.
   Per-frame cost and CO2 are calculated from recorded metrics.
```

## Phases

Each phase ends in a demo.

| # | Phase | Demo |
|---|---|---|
| 0 | Setup | Repo + docs, 4-node kind cluster, S3 storage with a `frames` bucket |
| 1 | One frame | A Blender container renders one frame as a K8s Job; the PNG lands in storage |
| 2 | Jobs and queue | `curl` a 20-frame job; fixed workers render all frames; Postgres tracks state |
| 3 | Scale to zero | KEDA added; watch workers go 0 → N → 0 in k9s |
| 4 | Chaos | SIGTERM handling, retries, max attempts; `chaos.sh` kills a node and every frame still completes |
| 5 | Observability | Metrics + Grafana: queue depth, frames/min, render time, idle workers |
| 5b | Traces | OpenTelemetry: one trace per frame, API → NATS → worker → DB |
| 6 | Cost and carbon | Per-frame cost and CO2, spot vs on-demand savings, `METHODOLOGY.md` |
| 7 | Dashboard | Next.js UI: jobs, live frame grid, cost and carbon views |
| 8 | GKE | Terraform, spot node pool, Artifact Registry, CI; full demo in the cloud |
| 9 | Polish | README, architecture diagram, recorded demo |

All phases were done on 2026-12-14; see [progress.md](progress.md).

**Stretch (after phase 9):** ML render-time predictor with experiment tracking
(done 2026-12-15 as ML-1 to ML-3, [ADR 0011](decisions/0011-render-time-model.md)),
carbon-aware region choice, GPU worker pool, a Go operator with a `RenderJob` CRD.

## Definition of done

Open the dashboard, submit a 100-frame job, watch workers scale up from zero, kill
a node, see the frames recover, watch workers scale back to zero, then see what the
job cost and its estimated CO2. Works on kind first, then on GKE deployed with
Terraform. README and diagram a recruiter understands in 5 minutes.

## Out of scope

Our own renderer, multi-tenant auth or billing, DCC tools other than Blender.
