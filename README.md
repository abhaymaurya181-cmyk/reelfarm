# ReelFarm

**A render farm on Kubernetes that scales to zero, survives losing nodes, and
tells you what every frame cost in dollars and CO2.**

You submit a Blender job in the web UI, and each frame becomes a message in a queue.
- KEDA starts render workers on spot nodes, from zero.
- If a node dies mid-frame, the frame is rendered again, and it still counts exactly once.
- When the queue is empty, everything scales back to zero.
- Every attempt is priced from the node it ran on.

![Demo: 100 frames, a spot node killed mid-job, every frame done, back to zero](docs/demo/demo.gif)

<sub>Recorded by `make record-demo`: Playwright drives the UI while a script kills a node.
Full run at 4× speed: [docs/demo/demo.mp4](docs/demo/demo.mp4).</sub>

**Status:** all phases (0–9) are done. It runs on a laptop (kind) and on GKE (Terraform).
How it was built, phase by phase: [docs/progress.md](docs/progress.md).

## What this project shows

| Skill | Where |
|---|---|
| Event-driven autoscaling to zero | KEDA scales workers on queue length (0 → N → 0). On GKE the cluster autoscaler also adds and removes spot nodes |
| Fault tolerance on spot capacity | NATS JetStream ack and redelivery, idempotent outputs, graceful SIGTERM; 5 chaos scenarios checked automatically |
| Observability | Prometheus metrics and a dashboard as code; OpenTelemetry traces from API → queue → worker in Tempo, linked by exemplars |
| FinOps and carbon | Cost per attempt from real node labels (spot vs on-demand, wasted retries); CO2e from power use and grid intensity ([method](docs/METHODOLOGY.md)) |
| Infrastructure as code | Terraform: GKE, a spot pool that can shrink to 0, Artifact Registry, buckets and a budget, all removed by `terraform destroy` |
| Keyless security | Workload Identity for pods, GitHub OIDC for CI: no service-account keys anywhere |
| CI | Tests, API contract check, manifest render, dashboard drift check; images pushed per commit SHA |
| Product UI | Next.js dashboard with a live frame grid and cost panel, behind an allowlist proxy; Playwright end-to-end test |
| MLOps | Render-time model: training data from the farm itself, MLflow tracking and registry (self-hosted), a promotion gate on unseen scenes, a predictor that follows the `@champion` alias, live drift monitoring in Grafana |

## Architecture

```mermaid
flowchart LR
  user([User]) --> ui["Web UI<br/>Next.js + allowlist proxy"]
  ui --> api["Job API<br/>FastAPI"]
  api -- "jobs, frames, attempts, cost" --> pg[("Postgres<br/>CloudNativePG")]
  api -- "1 message per frame" --> q[["NATS JetStream<br/>work queue"]]
  keda["KEDA"] -. "queue length" .-> q
  keda -. "replicas 0..N" .-> w
  subgraph spot ["Spot nodes (scale to zero)"]
    w["Render workers<br/>Blender"]
  end
  q -- "pull; ack after upload" --> w
  w -- "scene in, PNG out" --> s3[("Object storage<br/>SeaweedFS (S3) / GCS")]
  w -- "started / done / failed<br/>+ node pool, type, region" --> q
  q -- "events" --> api
  api -- "thumbnails" --> s3
  api & w -. "metrics" .-> prom["Prometheus<br/>+ Grafana"]
  api & w -. "OTel traces" .-> tempo["OTel Collector<br/>→ Tempo"]
  api -- "estimate" --> pred["Predictor<br/>render-time@champion"]
  train["Training Job"] -- "runs, models" --> mlflow[("MLflow<br/>Postgres + S3")]
  pg -- "training rows" --> train
  pred -- "follows alias" --> mlflow
```

- **Only the API writes to Postgres.** Workers report events through NATS. A
  frame is marked "done" once, even if it was rendered twice.
- **Cost is computed per attempt:** reserved CPU and memory × wall time × the
  price of the node's pool. Attempts killed mid-frame get an estimate.
  Prices and power figures live in one file, `api/reelfarm_api/costmodel.toml`.
- **The same manifests run in both places** (Kustomize base plus one overlay each):

| | kind (laptop) | GKE |
|---|---|---|
| Nodes | 1 on-demand + 2 "spot" containers with GKE's labels and taint | on-demand pool (1 node) + Spot VM pool (0–3 nodes) |
| Storage | SeaweedFS, S3 API, keys in a Secret | GCS with Workload Identity (no keys) |
| Images | built locally, `kind load` | built by GitHub Actions, Artifact Registry, tag = commit SHA |
| Created by | `make up` | `make gke-up` (Terraform) |

## Measured results

All numbers come from real runs and are recorded in [docs/progress.md](docs/progress.md).

| What | Result |
|---|---|
| 100-frame demo on kind, a spot node killed mid-job | **PASS**: 100/100 frames, exactly one each; 3 frames re-rendered; first frame started 6 s after submit (from 0 workers); peak 6 workers; done in 408 s; back to 0 workers 56 s later. $0.0173 total, 39.8% saved by spot, $0.00025 wasted by the kill ([output](docs/demo/demo-output.txt)) |
| Scale to zero (kind) | first worker ~4 s after submit; workers 0 → 4 → 0; back to 0 ~60 s after the last frame |
| Scale to zero (GKE) | first frame after 28 s (a spot VM boots); 3 spot nodes; back to 0 nodes ~11 min later |
| Chaos, 5 scenarios | all PASS: exactly one PNG and one counted attempt per frame ([table](docs/progress.md#phase-4-chaos-2026-12-14)) |
| Cost, 12 frames on GKE | $0.00099 total; spot saved 39.8% vs on-demand; 0.17 g CO2e |
| Same job, cleaner grid | 0.01 g CO2e in europe-north1 (39 g/kWh) vs 0.17 g in Mumbai (679 g/kWh) |
| Tracing | one trace per job across API and workers (153 spans for a 6-frame job); retries are visible |
| Render-time model | 10.9% mean error per frame on unseen scenes (baseline 14.9–16.6%). Live, drift took job error to 39%; retraining (gate → `@champion` → predictor swapped in 30 s, no redeploy) brought it to 23% ([details](docs/progress.md#ml-3-render-time-model-serving-and-monitoring-2026-12-15)) |

## Run it

### On a laptop (kind)

Needs Docker, kind, kubectl and Helm.

```bash
make up            # cluster, storage, monitoring, NATS, Postgres, KEDA
make render-one    # builds the worker, creates the demo scene, renders one frame
make deploy        # API, workers, UI
make demo          # the whole story: 100 frames, a node killed, back to zero, cost
make ui            # web UI on http://localhost:3001
make grafana       # dashboard on http://localhost:3000 (password in .env)
```

More targets:
- `make chaos`: 5 failure scenarios
- `make cost`: what the newest job cost
- `make watch`: queue and workers, live
- `make e2e`: browser test
- `make record-demo`: record the video again
- `make sweep`, `make dataset`, `make train`, `make mlflow`: the render-time model (data, training, MLflow UI)
- `make down`: delete the cluster

### On GKE

Needs gcloud, Terraform and a GCP billing account. Set `GCP_ACCOUNT`,
`GCP_BILLING_ACCOUNT` and `GITHUB_REPO` in `.env` (see `.env.example`).
It uses its own gcloud configuration and kubeconfig, so your other accounts are untouched.

```bash
make gke-bootstrap # gcloud config, project, Terraform state bucket
make gke-up        # Terraform, platform, CI-built images, demo scene
make gke-submit    # 12-frame job: spot nodes go 0 -> 3 -> 0
make gke-ui        # web UI on http://localhost:3001
make gke-down      # destroy everything Terraform made
```

While it runs, it costs about $0.16 an hour for the one on-demand node. Spot nodes
exist only while frames are rendering. A budget alert is set at about $10.

## Design decisions

Each choice, the options considered and why, is in [docs/decisions](docs/decisions):

1. [Tech stack](docs/decisions/0001-tech-stack.md)
2. [Worker image and scenes](docs/decisions/0002-worker-image-and-scenes.md)
3. [Queue, database, API](docs/decisions/0003-queue-database-api.md): why NATS JetStream, and why only the API writes
4. [Autoscaling](docs/decisions/0004-autoscaling.md): KEDA on queue length, down to zero
5. [Chaos testing](docs/decisions/0005-chaos-testing.md): what "correct" means after a failure
6. [Observability](docs/decisions/0006-observability.md) and [tracing](docs/decisions/0007-tracing.md)
7. [Cost and carbon](docs/decisions/0008-cost-and-carbon.md), with the [methodology](docs/METHODOLOGY.md)
8. [Web UI](docs/decisions/0009-web-ui.md)
9. [GKE, Terraform, keyless CI](docs/decisions/0010-gke.md)
10. [Render-time model](docs/decisions/0011-render-time-model.md): data, MLflow, gate, serving, drift

## What I would build next

- **Use the render-time estimate to schedule:** pick spot or on-demand per job to
  meet a deadline, and retrain on a schedule.
- **Carbon-aware placement:** run flexible jobs in the region or at the hour with the
  cleanest grid.
- **A GPU worker pool** with its own price and power figures.
- **A `RenderJob` custom resource** with a Go operator, so jobs are Kubernetes objects.
- Login (IAP), GitOps (Argo CD), Postgres backups, and server-sent events in the UI.

## Layout

```
api/        job API (FastAPI, SQLAlchemy, Alembic), event recorder, cost model
worker/     render worker (Blender + Python), queue consumer, storage backends
ui/         Next.js web UI, allowlist proxy, Playwright tests
ml/         render-time model: features, training + gate, predictor, data snapshot
infra/      kind config, Helm values, Kustomize base + overlays, Terraform
scripts/    everything behind the make targets
docs/       plan, progress, decisions, methodology, demo video
```
