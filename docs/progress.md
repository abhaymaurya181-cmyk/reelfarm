# Progress

| # | Phase | Status |
|---|---|---|
| 0 | Setup | ✅ done 2026-12-13 |
| 1 | One frame | ✅ done 2026-12-13 |
| 2 | Jobs and queue | ✅ done 2026-12-14 |
| 3 | Scale to zero | ✅ done 2026-12-14 |
| 4 | Chaos | ✅ done 2026-12-14 |
| 5 | Observability (metrics) | ✅ done 2026-12-14 |
| 5b | Traces | ✅ done 2026-12-14 |
| 6 | Cost and carbon | ✅ done 2026-12-14 |
| 7 | Dashboard | ✅ done 2026-12-14 |
| 8 | GKE | ✅ done 2026-12-14 |
| 9 | Polish | ✅ done 2026-12-14 |
| ML-1 | Render-time model: data | ✅ done 2026-12-14 |
| ML-2 | Render-time model: training + MLflow | ✅ done 2026-12-14 |
| ML-3 | Render-time model: serving + monitoring | ✅ done 2026-12-15 |

---

## Phase 0: Setup (2026-12-13)

### Built
- Repo with `CLAUDE.md`, the plan, and ADR 0001 (tech stack).
- `infra/kind/cluster.yaml`: 1 control plane + 3 workers. One `on-demand`
  worker and two `spot` workers. Labels copy GKE
  (`cloud.google.com/gke-spot`, `node.kubernetes.io/instance-type`).
- `scripts/cluster-up.sh`: creates the cluster, taints the spot nodes,
  generates local S3 credentials into `.env`, installs SeaweedFS and creates the
  `frames` bucket. Safe to re-run.
- `infra/k8s/storage/seaweedfs.yaml`: single-pod S3 storage, pinned to the
  on-demand node.

### Changed from the plan
- **MinIO → SeaweedFS.** MinIO's community edition is archived and unmaintained
  (no images since Oct 2025). SeaweedFS speaks the same S3 API. See ADR 0001.

### One-time machine setup
- Docker: `sudo systemctl enable --now docker`
- kind v0.33.0 and kubectl v1.37.4: official binaries, checked against their
  published SHA-256 sums, installed into `~/.local/bin` (no sudo needed).

### Demo
```bash
make up
make status
```

### Verified
- 4 nodes Ready (Kubernetes v1.37.0): `on-demand` worker plus two `spot` workers
  carrying the `cloud.google.com/gke-spot` taint.
- `seaweedfs` runs on the on-demand node. The `frames` bucket exists.
- S3 round trip through a port-forward: upload, download and delete worked
  with the generated keys; a wrong secret key got `SignatureDoesNotMatch`.
- 4 plain pods with no spot toleration all landed on the on-demand node, so
  the spot taint works.

### Learned
- Copying GKE's node labels and taints locally means the worker manifests won't
  change when we move to the cloud.
- SeaweedFS splits disk into fixed-size volumes. With the default 30 GB volume
  size, a 5 GiB disk fits zero volumes and writes fail. (Resized again in Phase 1.)
- `kubectl taint node/<name>` fails; `kubectl taint nodes -l <selector>` works
  and taints every matching node in one call.


---

## Phase 1: One frame (2026-12-13)

### Built
- ADR 0002: our own Blender image, a Python wrapper around Blender, generated scenes.
- `worker/Dockerfile`: `python:3.12-slim-trixie` + official Blender 5.3.1
  (SHA-256 checked), non-root. Image: `reelfarm-worker:0.1.0`, 1.46 GB.
- `worker/scenes/generate.py`: builds a scene from `complexity` (1–10) and a
  seed. Objects = (2 × complexity)², with an orbiting camera over 100 frames.
  Stores complexity/seed/object count in the file for the predictor later.
- `worker/reelfarm_worker/`: CLI with `make-scene` and `render-frame`. Logs one
  JSON line per event. Each frame gets a JSON record next to the PNG with node,
  pod, threads, Blender version, wall-seconds and CPU-seconds.
- `infra/k8s/jobs/`: `make-scene` (on-demand node) and `render-frame` (spot
  only: nodeSelector + toleration). Both are non-root, with a read-only root
  filesystem, all capabilities dropped and the RuntimeDefault seccomp profile.
- `cluster-up.sh` now also creates the `scenes` bucket and an `s3-credentials`
  Secret for workers.

### Demo
```bash
make up          # if the cluster is not running
make render-one
```
The script builds the image, loads it into kind, generates the scene, renders
frame 1 on a spot node and saves `output/frame_0001.png` + `.json`.

### Verified
- A full run takes 16 s once the image is built.
- The render pod ran on `reelfarm-worker2` (spot). Frame 1 took 5.6 s wall and
  9.2 CPU-seconds with 2 threads. The output is a 640×360 PNG and looks right.

### Learned
- **`libgl1` pulls in all of Mesa + LLVM (~150 MB).** Headless Blender links
  `libGL.so.1` but never opens a GL context, so we unpack only the libglvnd
  loader packages. `ldd` in the build fails it if a library goes missing.
- **Blender threads must match the CPU limit.** The downward API passes
  `limits.cpu` as `BLENDER_THREADS`. Otherwise Blender sees all 12 host cores
  and gets throttled by the CFS quota.
- **CPU-seconds ≠ wall-seconds.** 9.2 CPU-s in 5.6 s means ~1.6 of 2 cores were
  busy. Cost will be based on what we pay for (requested cores × wall time) and
  CO2 on CPU-seconds. Phase 6 makes this exact.
- **SeaweedFS creates 7 volumes per bucket.** With `-volume.max=8`, the second
  bucket got no space and uploads failed with `InternalError`. Now: 128 MB
  volumes, up to 64, on a 10 Gi disk.
- `kubectl wait` watches one condition only. Waiting for `complete` hangs when a
  Job fails, so the script polls for Complete *or* Failed.
- Inside the SeaweedFS pod `localhost` resolves to IPv6, but the filer listens
  on IPv4: use `127.0.0.1`.

### Known limits (fix later)
- The SeaweedFS filer (port 8888) has no auth inside the cluster. The demo
  script uses it to copy frames out. (Fixed in Phase 2: NetworkPolicy.)
- Scene name, frame and job id are fixed in the Job manifest. Phase 2 replaces
  this with the API + queue.

### Next
Phase 2: the Job API (FastAPI + Postgres) splits a job into frames and puts
them on NATS JetStream. A fixed set of workers renders all of them.


---

## Phase 2: Jobs and queue (2026-12-14)

### Built
- ADR 0003: NATS JetStream, CloudNativePG, FastAPI + SQLAlchemy async + Alembic,
  "only the API writes to Postgres", uv lockfiles.
- **NATS JetStream** (Helm, 2 Gi disk, on-demand node). Two streams:
  - `FRAMES` (`render.frames`): a work queue. One message per frame. Consumer
    `workers`: ack wait 30 s, max 5 deliveries.
  - `EVENTS` (`render.events.<job>`): workers report started / done / failed.
    Kept 7 days.
- **Postgres** via the CloudNativePG operator: one `Cluster` named
  `reelfarm-db`. The operator makes the `reelfarm-db-app` Secret with a ready URI.
- **API** (`api/`, image `reelfarm-api:0.1.0`): FastAPI.
  - `POST /jobs` saves the job and its frames, then puts one message per frame
    on `FRAMES` (with `Nats-Msg-Id`, so a re-send is not a duplicate).
  - `GET /jobs`, `GET /jobs/{id}`: progress counts and per-frame details.
  - A background task reads `EVENTS` and updates Postgres. It acks only after
    the DB commit. A small pure state machine makes repeats harmless
    ("done" is final).
  - Alembic migrations run in an initContainer before the API starts.
- **Workers** (`reelfarm-worker:0.2.0`): a Deployment of 3 pods on spot nodes,
  `work` mode. Each pulls one frame, sends a heartbeat (`in_progress`) every
  10 s, uploads the PNG + JSON record, publishes "done", and only then acks.
  On an error it naks with a growing delay; on the 5th try it gives up.
- **NetworkPolicy** `seaweedfs-s3-only`: other pods can reach SeaweedFS only on
  the S3 port (8333, needs keys).
- Both Python projects now use `uv` with lockfiles.
- `scripts/deploy.sh` (build + load + apply) and `scripts/submit-job.sh`
  (submit, watch progress, print a summary).

### Demo
```bash
make up            # cluster, storage, NATS, Postgres
make render-one    # once, creates the demo-c3 scene
make deploy        # API + 3 workers
make submit-job    # 20 frames
```

### Verified
- **20-frame job: 20/20 done in 71 s.** Frames spread over both spot nodes
  (worker3: 13, worker2: 7; worker3 runs 2 of the 3 pods). About 9.8 s per
  frame, no retries.
- **Worker killed mid-render** (9-frame job, pod force-deleted after 8 s):
  9/9 done. The lost frame went back to the queue and finished on attempt 2.
  No frame was lost and none was counted twice.
- Migrations created `jobs` and `frames`; the API answers `/healthz` and `/readyz`.
- Workers wait until the API creates the stream, then log `worker_ready`.
- **NetworkPolicy works on kindnet:** from another pod, port 8333 answers;
  ports 8888 (filer) and 9333 (master) time out.
- API unit tests: 5 passed (event state machine).

### Learned
- **Ack late, not early.** The worker acks only after the upload and the
  "done" event. If the pod dies before that, JetStream redelivers after the ack
  wait. Like a Kubernetes Job's `backoffLimit`, but per frame.
- **Heartbeats let ack wait stay short.** A 30 s ack wait would kill slow
  frames, so the worker calls `in_progress()` every 10 s. A dead pod stops
  sending them and its frame comes back within 30 s.
- **One writer for the DB.** Workers only publish events; the API is the only
  writer. Same idea as a Kubernetes controller: many reporters, one reconciler.
- **Slow network hurts most.** Big pulls (265 MB Postgres image from ghcr) kept
  failing inside kind with "connection reset". Fix: `docker pull` on the host
  (retries per layer), then `kind load docker-image`. Stale half-done pulls in
  containerd blocked new ones until containerd on that node was restarted.
- `alembic` run as a command does not put the current folder on the import
  path: `prepend_sys_path = .` in `alembic.ini` fixes it.

### Known limits (fix later)
- NATS has no auth inside the cluster yet.
- No outbox: if the API crashes between saving a job and publishing all its
  frames, some frames stay "queued" forever. Fine for now; noted in ADR 0003.
- `submit-job` needs the scene to exist (`make render-one` creates it).
- Workers are a fixed 3 pods that sit idle when the queue is empty.

### Next
Phase 3: KEDA scales workers on queue length, from zero to N and back to zero.


---

## Phase 3: Scale to zero (2026-12-14)

### Built
- ADR 0004: KEDA scales the Phase 2 worker Deployment; workers stop gently.
- **KEDA** 2.21.1 (Helm, on-demand node), installed by `cluster-up.sh`.
- `infra/k8s/worker/scaledobject.yaml`: KEDA's `nats-jetstream` scaler reads
  the `workers` consumer lag from the NATS monitoring port. 0 to 6 workers, one
  per 5 waiting frames, checks every 5 s, goes to 0 after 60 s idle. KEDA
  creates the HPA (`keda-hpa-worker`) from this.
- The worker Deployment has no `replicas:` any more (KEDA owns it) and
  `terminationGracePeriodSeconds: 60`.
- **Gentle stop** (`reelfarm-worker:0.3.0`): on SIGTERM the worker stops
  fetching, finishes its frame, uploads, acks and exits. A frame fetched just as
  the stop comes in is handed back at once (`nak`).
- `make watch` (`scripts/watch.sh`): waiting frames, frames being rendered,
  worker count and pods per node, every 2 s.

### Demo
```bash
make watch         # terminal 1
make submit-job    # terminal 2
```
Workers go 0 → 4 → 0.

### Verified
- **0 → 4 → 0.** Empty queue: 0 worker pods. A 20-frame job woke the first
  worker in about 4 s and reached 4 (20 ÷ 5) about 15 s in. 20/20 done, no retries,
  frames on both spot nodes. Back to 0 about 60 s after the last frame.
- **SIGTERM mid-render** (`kubectl delete pod`, the same signal a scale-down or a
  spot reclaim sends): the log shows `stop_requested` 1 s into frame 1, then
  `frame_done`, then `worker_stopped`. No retry; the job finished 10/10.
- **Idle pods exit in about 2 s** after KEDA sets replicas to 0.

### Learned
- **KEDA = HPA + outside metrics + zero.** It owns 0 ↔ 1 itself and hands
  1 ↔ N to an HPA it creates. The HPA alone has `minReplicas: 1`.
- **Don't set `replicas:` in a scaled Deployment.** Every `kubectl apply`
  would reset it and fight the autoscaler.
- **Python as PID 1 ignores SIGTERM** unless it installs a handler. The old
  worker was always killed after the grace period. Now
  `loop.add_signal_handler` turns SIGTERM into "finish and leave".
- **`nc.drain()` waited 30 s** on the pull subscription before exiting. Every
  event is already confirmed by JetStream, so `flush()` + `close()` is
  enough: idle pods went from 33 s to 2 s.
- **The NATS monitoring port (8222) is only on the `nats-headless` Service.**
  With the normal Service, KEDA timed out and the ScaledObject stayed not
  Ready. It still looked like it worked, because "no metric" also means 0.
- **More workers on one laptop = slower frames.** 1 worker: ~10 s per frame;
  4 workers: 16–21 s, because they share the same 12 host cores. Wall time is
  not a fixed property of a frame. This matters for cost in Phase 6.

### Known limits (fix later)
- A scale-down from N to fewer workers mid-job uses the HPA's default 5-minute
  window, so in practice workers drop only at the end. The gentle stop makes an
  earlier drop safe; tuning `advanced.horizontalPodAutoscalerConfig` is left
  for when jobs get long.
- Locally, `maxReplicaCount` 6 is a CPU guess, not tied to the node pool.
  On GKE the cluster autoscaler adds spot nodes for pending pods (Phase 8).

### Next
Phase 4: chaos. Kill spot nodes and pods mid-job (like a spot preemption) and
prove no frame is lost or rendered twice.


---

## Phase 4: Chaos (2026-12-14)

### Built
- ADR 0005: our own chaos script; "at-least-once work, exactly-once result".
- **`attempts` table** (migration 0002, API `0.2.0`): one row per delivery of a
  frame, with pod, node, status, timings and `counted` (the result we kept).
  New endpoint `GET /jobs/{id}/attempts`. Phase 6 (cost) and 7 (dashboard) will
  use it.
- **Bug fix in the event state machine:** a late "failed" from an old attempt
  could put a frame that a newer attempt was rendering back to "queued". Events
  from older attempts now only count if they are a "done". 3 new tests (8 total).
- **Workers behave like GKE spot:** `terminationGracePeriodSeconds: 25` (fits
  in the ~30 s spot notice) and 30 s `not-ready`/`unreachable` tolerations
  (default 300 s), so a dead node's workers are replaced quickly.
- `scripts/chaos.sh` (`make chaos`): 5 scenarios, each followed by
  `scripts/chaos_check.py`, which prints PASS/FAIL, extra attempts and wasted
  render seconds. It brings stopped nodes back at the end.

### Demo
```bash
make chaos           # all 5, about 6 min
./scripts/chaos.sh 3 # just one
```

### Verified (full run, back to back)
```
scenario      result    time  frames  attempts  extra  wasted s  nodes
pod-sigkill   PASS       43s      12        13      1       3.1  worker2
spot-preempt  PASS       56s      16        16      0       0.0  worker2 worker3
node-crash    PASS      140s      16        19      3      20.7  worker2 worker3
api-restart   PASS       44s      12        12      0       0.0  worker2
poison-frame  PASS       52s       2        10      8       0.1  worker2

5/5 scenarios passed
```
PASS means: every frame done, **exactly one PNG per frame** in S3, exactly one
counted attempt per frame, and no worker on the on-demand node. For the poison
frame: each frame failed after exactly 5 attempts, and the job is marked failed.

### Learned
- **Exactly-once work is not possible; exactly-once results are.** A frame
  killed after upload but before ack is rendered again. A fixed output key +
  "done is final" makes that harmless; the `attempts` table makes it visible.
- **A drain is a spot notice.** With taint + drain (25 s) before the node
  stopped, running frames finished: 0 extra attempts. Without warning
  (`docker kill`), 3 frames were lost and redelivered.
- **A node crash is the slowest failure (140 s for 16 frames).** Frames come
  back after the 30 s ack wait, but new workers only start after the node is
  marked not-ready (~40 s) plus our 30 s toleration. With the default 300 s
  toleration, dead pods would have counted as capacity for 5 minutes.
- **A frame redelivered after a crash also waits for a free worker.** The first
  wasted-seconds estimate counted that queue wait as work (153 s for 3
  frames). Now capped at the frame's real render time: ~21 s.
- **The API is not on the hot path.** With the API down, workers kept rendering
  and publishing events; `EVENTS` held them and the API caught up after restart
  (0 extra attempts).
- **SIGKILL from inside a pod does not work on PID 1.** The kernel ignores it
  for a namespace's init process. The script kills the worker's PID from the
  node instead (`crictl inspect` → pid → `kill -9`), like the OOM killer.
- A stopped or killed kind node comes back with `docker start`. Its old pods
  stay `Unknown` until its kubelet returns, then are cleaned up.

### Known limits (fix later)
- Wasted seconds for a dead attempt are an estimate: we never hear from a dead
  worker. Logging heartbeats per attempt would make it exact.
- We have not tested `docker stop` on a node *without* a drain first (does the
  kind node send SIGTERM to pods on shutdown?). On GKE the drain-like notice
  comes from the platform, so the drain path is the one that matters.
- No network faults (latency, partitions). Chaos Mesh is the stretch goal for that.
- Still no outbox in the API, and NATS still has no auth.

### Next
Phase 5: observability. Prometheus + Grafana for queue depth, workers,
frame times and errors; OpenTelemetry traces from API to worker.


---

## Phase 5: Observability, metrics (2026-12-14)

### Built
- ADR 0006: kube-prometheus-stack, `prometheus_client`, no job IDs in labels,
  dashboard as code.
- **kube-prometheus-stack** 96.2.1 in the `monitoring` namespace: Prometheus
  (2 days, 5 Gi), Grafana, kube-state-metrics, node-exporter. Alertmanager off.
  Installed by `cluster-up.sh` before NATS (NATS's PodMonitor needs the CRDs).
  Grafana admin password generated into `.env`.
- **NATS exporter sidecar** with `-jsz=all`: frames waiting / in flight per
  consumer.
- **API `/metrics`** (`reelfarm-api:0.3.0`): jobs and frames submitted, events
  recorded by type, retries, wasted render seconds, event lag (worker → DB).
  Counted only after the DB commit, so a retried event is not counted twice.
- **Worker `/metrics` on :9000** (`reelfarm-worker:0.4.0`): frames done/failed,
  render-seconds histogram, CPU seconds, `busy` (1 while rendering).
- `ServiceMonitor` (API) and `PodMonitor` (workers; they have no Service).
  The PodMonitor adds `node` and `pod` labels from Kubernetes.
- **Dashboard as code:** `infra/k8s/monitoring/gen_dashboard.py` writes a
  ConfigMap; Grafana's sidecar loads it. 14 panels: queue, workers
  (wanted / ready / busy / idle), frames/min by node, render p50/p95, CPU used vs
  requested, retries / failures / wasted, API event lag, submissions.
- `make grafana` (http://localhost:3000) and `make dashboard` (regenerate + apply).

### Demo
```bash
make grafana         # terminal 1; open http://localhost:3000 → ReelFarm folder
make submit-job      # terminal 2
./scripts/chaos.sh 1 # a retry shows up
```

### Verified
Every panel's query was run against Prometheus over a 20-frame job plus chaos
scenario 1. All have data:
- queue peaked at 19 waiting / 5 rendering; workers 0 → 4 → 0 (wanted, ready
  and busy all reached 4);
- frames/min split over both spot nodes (peak 11.5/min); render p50 12.3 s,
  p95 14.7 s;
- workers used 6.4 of 8 requested cores at peak;
- the SIGKILL showed up as 1 retry; API event lag p95 0.2 s.
- Prometheus targets: 24 monitoring targets + NATS + API, all up.

### Learned
- **A ServiceMonitor selects Services by their labels**, not the pods'. Our
  `api` Service had none, so it was silently not scraped. Fixed by labelling it.
- **Counters in short-lived pods undercount.** A worker can finish frames
  before its first scrape, and its series vanishes when KEDA removes it. Worker
  counters said 30.8 frames for 32. Totals now come from the API (long-lived);
  worker metrics are for rates, render time and `busy`.
- **Labelled counters don't exist until first used.** "failed" showed NO DATA,
  not 0. `or vector(0)` fixes the panel.
- **Idle workers are real:** for the 60 s KEDA cooldown, all 4 workers are
  ready but not busy. That is paid-for idle time, which Phase 6 will price.
- **Used vs requested CPU:** workers used ~6.4 of 8 requested cores. The gap
  is reserved but unused; spot pricing is per requested core.
- **No job IDs in labels.** Each label value is a time series; per-job detail
  stays in Postgres.

### Known limits (fix later)
- Wasted render seconds in metrics only include what workers report (duplicate
  "done" or a failure). Work lost in a crash is estimated only by the chaos
  checker. Heartbeat timestamps per attempt would fix both.
- No alert rules yet (Phase 9).
- Grafana's default Alertmanager datasource is present but unused.

### Next
Phase 5b: OpenTelemetry traces. One trace per frame: `POST /jobs` → NATS
(trace context in message headers) → worker render + upload → event → DB.


---

## Phase 5b: Traces (2026-12-14)

### Built
- ADR 0007: Tempo, SDK → OTel Collector → Tempo, own NATS propagation, one
  trace per job.
- **Tempo** 3.1.2 (chart `grafana-community/tempo` 3.2.2; the `grafana/tempo`
  chart is deprecated): single binary, 24 h, 5 Gi, OTLP only.
- **OTel Collector** 0.166.0 (`opentelemetry-collector-k8s`): OTLP/HTTP in,
  `k8s_attributes` + batch, OTLP/gRPC out to Tempo.
- **API** (`reelfarm-api:0.4.0`): FastAPI + SQLAlchemy instrumentation;
  `nats.publish` span per frame that injects `traceparent` into the NATS
  headers; `event.record` span that extracts it from worker events.
- **Worker** (`reelfarm-worker:0.5.0`): spans `queue.wait` (from the stream
  timestamp), `frame.started` (flushed at once), `frame.render` → `scene.fetch`,
  `blender.render`, `s3.upload`, plus botocore S3 spans. Events carry the
  trace context back to the API. JSON logs include `trace_id`. The render-time
  histogram records the `trace_id` as an exemplar.
- **Grafana:** Tempo datasource; Prometheus exemplars link `trace_id` to
  Tempo; Prometheus runs with `exemplar-storage`. Dashboard: exemplar dots on
  render time, and a "Recent jobs (traces)" table.

### Demo
```bash
make grafana            # http://localhost:3000
make submit-job         # then: dashboard → "Recent jobs (traces)" → click a trace
./scripts/chaos.sh 1    # the killed attempt shows as frame.started with no render
```

### Verified
- **One trace per job.** A 6-frame job: 153 spans over `reelfarm-api` and
  `reelfarm-worker`. Per frame: `nats.publish` → `queue.wait` (3–5 s) →
  `frame.started` → `frame.render` (~9 s: Blender 8.9 s, upload 0.04 s), each
  `event.record` with its SQL under the worker span that sent it.
- **Retries are visible.** Chaos SIGKILL (12 frames, PASS): frame 1 shows
  attempt 1 `frame.started` with no `frame.render`, then attempt 2 started and
  rendered.
- **S3 spans complete:** `GetObject` per scene download, 2 `PutObject` per frame.
- **Exemplars:** 14 stored in Prometheus, each with a `trace_id` that opens in
  Tempo; Grafana's Prometheus datasource links them; Tempo datasource healthy.

### Learned
- **Context crosses a queue only if you carry it.** There is no OTel library
  for nats-py; `inject()` on publish and `extract()` on consume is all it takes:
  the same W3C `traceparent` as HTTP, just in NATS headers.
- **A killed process never sends its open span.** Spans are exported when they
  end. So the worker sends a short `frame.started` span and flushes before
  rendering: a crash leaves "started, never rendered" in the trace.
- **Thread pools lose context.** `asyncio.to_thread` copies contextvars, so
  render spans stay in the trace. boto3's transfer thread pool does not, so the
  PNG upload and scene download first showed up as separate traces. Fixed with
  `TransferConfig(use_threads=False)` (files are ~1 MB).
- **Exemplars only travel in OpenMetrics format.** Prometheus asks for it by
  default; the classic text format drops them.
- **Collector component names changed** (`otlp` exporter → `otlp_grpc`,
  `k8sattributes` → `k8s_attributes`). The chart translates old names; our
  values use the new ones.

### Known limits (fix later)
- 100% sampling. On GKE: parent-based ratio sampling (Phase 8).
- Many small SQL spans (~25 per frame). Fine locally; a span filter in the
  Collector would trim them.
- No logs pipeline yet: `trace_id` is in the worker logs, but they stay in
  `kubectl logs` (Loki would link logs ↔ traces).

### Next
Phase 6: cost and carbon per frame. Price requested cores × wall time at GKE
spot rates, plus wasted re-renders; CO2 from CPU-seconds and grid intensity.

---

## Phase 6: Cost and carbon (2026-12-14)

### Built
- `api/reelfarm_api/costmodel.toml`: pinned numbers. e2-standard-4 in
  asia-south1 costs $0.161/h on-demand and $0.097/h spot. CCF power
  coefficients, PUE 1.10, grid 679 g/kWh (Mumbai) vs 39 (Finland).
- `costing.py`: pure functions. Cost = reserved CPU and memory × wall time × unit
  price. Energy follows the CCF min/max watts model. CO2 = energy × grid
  intensity. There is also an estimate for killed attempts.
- Worker 0.6.0 reads its own node's labels once (new ServiceAccount + ClusterRole
  `get nodes`). Its CPU and memory requests come from the downward API. Every
  event now carries pool, machine type, region and requests.
- API 0.5.0: migration `0003` adds cost columns to `attempts`. Each attempt is
  priced when its `done`/`failed` event is recorded. `GET /jobs/{id}/cost`
  reports totals, spot savings, waste, CO2, a clean-region what-if and a
  per-frame list.
- Prometheus counters `reelfarm_cost_usd_total{pool,result}`, on-demand what-if,
  energy and CO2. Grafana: 6 stats (24 h) + cost/h by pool + CO2/h.
- `make cost [JOB=<id>]`, `docs/METHODOLOGY.md`, ADR 0008.
- Nodes get `topology.kubernetes.io/region=asia-south1` (cluster-up.sh).

### Demo
```
make submit-job   # or: ./scripts/submit-job.sh 6
make cost
```

### Verified
- 6-frame job, all on spot: $0.00073 total ($0.00012 per frame, 0.021 g CO2e).
  On-demand would cost $0.00121, so spot saved 39.8%. Checked by hand: 2 vCPU + 1 GB
  on spot is $0.0337/h, × 13 s = $0.00012.
- Chaos scenario 1 (SIGKILL) PASS. The killed attempt was estimated at 5.5 s and priced
  as $0.00005 of waste, the same 5.5 s `chaos_check.py` measures independently.
- Prometheus: cost by pool and result, on-demand what-if, CO2. The 24 h savings
  PromQL gives 39.8%. Grafana loaded 23 panels, including 8 for cost and carbon.
- 19 API tests pass (8 state machine, 8 costing, 3 cost report).
- Worker log `node_info`: pool spot, e2-standard-4, asia-south1, 2 vCPU, 1 GB.

### Learned
- **Spot changes cost, not carbon.** Same hardware, same energy. Region choice
  changes carbon about 17× (679 vs 39 g/kWh). Spot changes cost by about 40%.
- **Pay for what you reserve.** We charge the CPU request, not the CPU actually
  used. An over-sized request shows up as cost, which is the incentive you want
  (FinOps "rightsizing").
- **The downward API cannot read node labels.** Pod fields and resources are
  fine; node labels need an API call (or a mutating webhook).
- **`str.replace` replaces every match.** A scripted edit added the cost
  columns to both `Frame` and `Attempt` (they share lines). Unit tests passed;
  the first real insert failed. Schema bugs need a test against a real database.

### Known limits (fix later)
- Render cost only: no disks, network, control plane or the on-demand node that
  runs Postgres, NATS and storage. Idle worker time between frames isn't counted either.
- Prices are list prices from a third-party listing, dated. Check them against the
  GCP calculator before quoting them.
- Location-based carbon only. No embodied carbon.
- Killed-attempt cost is in the per-job report only, not in Prometheus.
- No integration test against Postgres (would have caught the model bug).

### Next
Phase 7: dashboard. Next.js UI with jobs, a live frame grid, and cost and carbon views
built on `GET /jobs`, `/jobs/{id}` and `/jobs/{id}/cost`.

---

## Phase 7: Web UI (2026-12-14)

### Built
- `ui/`: Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4,
  TanStack Query, Recharts. Packages pinned exactly; pnpm lockfile committed.
  - `/`: jobs list (status, progress bar, time) + "New job" form (scene
    dropdown, frame range, samples).
  - `/jobs/[id]`: live frame grid (colour per status, PNG thumbnail when done,
    retry badge, node name), cost and carbon panel (6 stats, spot vs on-demand,
    Mumbai vs Finland CO2, cost per frame chart kept vs wasted), and an "Open trace
    in Grafana" link (TraceQL on `job.id`).
- **Backend-for-frontend:** `src/app/api/[...path]/route.ts` forwards an allowlist
  to `http://api:8000`. `/metrics` and `/readyz` are not reachable from the browser.
- **API 0.6.0:** `GET /scenes`, and `GET /jobs/{id}/frames/{n}/image` (streams the
  PNG from SeaweedFS, `Cache-Control: immutable`). `GET /jobs/{id}/cost` now has
  a typed response model. Read-only S3 credentials were added to the API.
- **Contract:** `make api-types` exports `app.openapi()` from the Python code and
  generates `ui/src/lib/schema.d.ts`. A changed API field breaks `pnpm build`.
- Image `reelfarm-ui:0.1.0` (Next.js standalone, Node 24.24 slim, non-root,
  read-only root filesystem), Deployment + Service on the on-demand node.
  `make ui` port-forwards it to `localhost:3001`.
- ADR 0009.

### Demo
```
make ui      # open http://localhost:3001, click Render, watch the grid fill in
```

### Verified
- Submitted a 12-frame job from the form. The page redirected to the job; 3 frames
  started rendering (worker2/worker3) within 10 s; the grid filled live and the job
  finished in 53 s. Thumbnails, cost ($0.00141, 39.8% spot saving, 0.249 g CO2e)
  and chart all render.
- Chaos job: frame 2 shows a retry badge (2 attempts); the cost panel shows
  "1 killed, estimated".
- The BFF returns 404 for `/api/metrics`. Scenes and jobs pass through.
- The "Open trace" TraceQL query finds the job's trace in Tempo (`POST /jobs`).
- `pnpm build` and `tsc` are clean; 20 API tests pass.

### Learned
- **One field, two meanings.** The worker stores `output_key` as
  `bucket/key`, and the new image endpoint first used it as a bare key (500,
  NoSuchKey). Unit tests passed because nothing read S3 that way before. There is
  now a test for it. A clearer schema would store bucket and key separately.
- **BFF = an API gateway in miniature.** Same idea as a Kubernetes Ingress
  with path rules, but in app code: an allowlist decides what the browser can reach.
- **Poll only while something changes.** The `refetchInterval` function returns
  `false` once a job is done, so an idle UI makes no requests.
- **The API is the contract.** OpenAPI → TypeScript is the frontend version
  of the Postgres migrations: one source of truth, checked at build time.

### Known limits (fix later)
- No login (local only). Phase 8 decides: IAP or a private Ingress on GKE.
- Polling, not push. Server-Sent Events are the upgrade.
- Thumbnails are full PNGs (about 470 KB each); a thumbnail size would cut that 20×.
- No UI tests yet (Playwright would cover submit → done).
- The Grafana link assumes `make grafana` on `localhost:3000` (`GRAFANA_URL`).

### Next
Phase 8: GKE. Terraform for the cluster (spot node pool, min 0), Artifact
Registry, CI that builds the three images; the full demo in the cloud, then
`terraform destroy`.

---

## Phase 8: GKE, Terraform and keyless CI (2026-12-14)

### Built
- **Storage interface.** Worker and API read and write through one `Store`
  (`STORAGE_BACKEND=s3` → SeaweedFS on kind, `gcs` → Google Cloud Storage).
  API and worker are now 0.7.0.
- **Kustomize.** `infra/k8s` is the base; `infra/overlays/kind` adds SeaweedFS and
  S3 settings; `infra/overlays/gke` sets the GCS buckets, Artifact Registry images
  tagged with the commit SHA, and at most 3 workers. Helm charts for the platform
  moved to `scripts/platform-up.sh`, shared by kind and GKE.
- **Terraform (`infra/terraform`).** VPC, GKE Standard (zonal, asia-south1-a), an
  `on-demand` pool (1 × e2-standard-4) and a `spot` pool (0..3, tainted),
  a minimal node service account, Artifact Registry with cleanup, two buckets,
  bucket IAM straight to the Kubernetes ServiceAccounts (no keys), a budget
  with alerts, and the GitHub Workload Identity Federation pool. State lives in a
  versioned GCS bucket.
- **CI (`.github/workflows/ci.yml`).** On every push: API tests, a worker import check,
  the API contract (`openapi.json` must match the code), UI typecheck and build,
  both overlays render, and the dashboard has not drifted. On `main`: build and push the three images
  to Artifact Registry using GitHub OIDC (no service-account key).
- **Scripts.** `make gke-bootstrap` (gcloud config, project, state bucket, tfvars),
  `make gke-up` (Terraform → platform → wait for CI images → apply overlay →
  demo scene), `make gke-submit`, `gke-ui`, `gke-grafana`, `gke-down`. A separate
  gcloud configuration and kubeconfig file keep other accounts untouched.
- UI: GKE node names are shortened on the frame tiles (`spot-66vb`).
- ADR 0010.

### Demo
```
make gke-bootstrap && make gke-up
make gke-submit      # 12 frames; spot nodes 0 -> 3 -> 0
make gke-ui          # http://localhost:3001
make gke-down
```

### Verified
- `terraform apply` built the cluster; nodes are labelled by GKE itself
  (`cloud.google.com/gke-spot`, instance type, region), with no fake labels.
- CI pushed `reelfarm-{api,worker,ui}` for the commit; `gke-up` deployed exactly
  that SHA. `make-scene` wrote `demo-c3.blend` to GCS through Workload Identity.
- 12-frame job: queued 28 s while the first spot node booted, then KEDA went to
  3 workers and the cluster autoscaler to 3 spot nodes; done in 110 s
  (avg 8.8 s per frame). Frames spread over 3 spot nodes.
- Cost model unchanged: $0.00099 for 12 frames, 39.8% saved by spot,
  0.17 g CO2e (Mumbai grid). The worker read real GKE node labels.
- The UI on GKE shows the grid, PNG thumbnails (read from GCS) and the cost panel.
  The job's trace is in Tempo.
- Scale-down: workers 3 → 0 about 1 min after the job; spot nodes 3 → 0 about 11 min
  later (cluster autoscaler waits ~10 min before removing an idle node).

### Learned
- **A shared project has history.** The project already had a `github`
  identity pool, so ours is now `reelfarm-github`. Names in shared places need a prefix.
- **Order matters across systems.** Bucket IAM for Kubernetes ServiceAccounts
  needs the cluster's identity pool (`<project>.svc.id.goog`), which exists only
  once the cluster does. Terraform can't see that link, so `depends_on` says it.
- **The billing currency is part of the API.** The budget is rejected unless it
  uses the account's currency (INR here).
- **CI found real drift on its first run.** The API version bump changed
  `openapi.json`; the contract check caught it.
- **Pin what exists.** `setup-uv` publishes no `v10` major tag; check every tag
  before relying on it.
- **Cold start is the cost of scale-to-zero.** The first frame waited about 28 s for a spot
  node. A warm node would be faster but costs money all day.

### Known limits (fix later)
- No login; UI and Grafana are port-forwarded only. IAP is the next step.
- One zone, so a zone outage stops the farm.
- `gke-up` deploys from a laptop; GitOps (Argo CD) would make the cluster pull.
- Postgres has one instance and no backups to GCS.
- Torn down after the demo with `make gke-down`. Lesson: deleting a cluster leaves
  PVC disks behind, so `gke-down` now deletes the namespaces first and waits for them.

### Next
Phase 9: polish. README with an architecture diagram, a recorded demo, and a
clean "how to run" for both kind and GKE.

---

## Phase 9: Polish (2026-12-14)

### Built
- **`make demo`**: the plan's definition of done as one script that passes or fails:
  workers at 0 → submit 100 frames → at 30 done, a spot node dies with no
  warning → every frame checked exactly once (the chaos checker) → workers back to
  0 → cost and CO2. Shares `scripts/lib/farm.sh` with `make chaos`.
- **`make record-demo`**: Playwright submits the job in the real UI and records
  the browser while `demo.sh` kills the node; then it shows Grafana over the run.
  ffmpeg makes `docs/demo/demo.mp4` (4×) and `demo.gif` (20×, 4 MB).
- **`make e2e`**: Playwright smoke test (submit → done, thumbnail, cost panel
  counts every frame, `/api/metrics` blocked). This is the UI test that Phase 7 listed as missing.
- **README for a recruiter:** pitch, GIF, a skills table, a Mermaid diagram,
  kind vs GKE, measured results, how to run it, the 10 ADRs, and what comes next.
- **Fixes found by recording the demo:**
  - Grafana's "Wasted render" read 0 s after a node kill: a dead worker never
    reports, so only the cost report estimated it. Now the event recorder
    estimates dead attempts when the frame finishes, using the same function
    as the report (`costing.dead_attempts`), so the two agree. API 0.7.1.
  - The UI cost panel stopped polling up to 4 s before the job ended and showed
    99 of 100 frames. The job status is now part of the query key. UI 0.1.2.
- `gke-down` deletes PVC disks before the cluster and gets a fresh token
  before `terraform destroy` (found in the Phase 8 teardown).

### Demo
```
make demo          # PASS/FAIL in the terminal
make record-demo   # the video in docs/demo/
```

### Verified
```
frames                       100
first frame started after    6s (workers start from 0)
peak workers                 6
spot node killed             reelfarm-worker2 at 30 frames
frames retried               3
job time                     408s (submit to last frame)
back to 0 workers            56s after the job
every frame exactly once     PASS
```
- Cost: $0.01731 total, 39.8% saved by spot, $0.00025 wasted (3 killed attempts,
  estimated); 2.66 g CO2e vs 0.15 g on a clean grid. The UI shows the same total.
- Grafana shows the queue draining from 100, workers 0 → 6 → 0, and 27 s of
  wasted render at the kill (the checker measured 26.8 s).
- 22 API tests pass; `make e2e` passes; `tsc` is clean.

### Learned
- **Recording a demo is a test.** Watching the run found two real bugs (live
  waste, stale cost) that every unit test had missed.
- **Measure from the data, not the script.** The first recording said "first
  frame after 1 s" because the script started its clock late. Times now come from
  the job's own database timestamps.
- **Metrics lag.** Prometheus scrapes every 30 s, so a dashboard opened right after
  scale-down still shows 6 workers. The recorder waits 45 s.
- **kind nodes share one CPU.** With 6 workers × 2 threads on a 12-core laptop,
  a frame takes ~25 s instead of ~9 s. On GKE each spot node has its own vCPUs.
- **Don't edit a running bash script.** Bash reads the file as it goes, so a
  trial run broke mid-way when I edited it.

### Known limits
- The demo kills a kind node and restarts it; on GKE a lost node is replaced,
  not restarted. `make gke-submit` shows the GKE side.
- The video is from kind; a GKE recording would need the cluster up (~$0.16/h).

---

## ML-1: Render-time model, training data (2026-12-14)

### Built
- **Scene features.** `generate.py` writes `<scene>.json` next to the `.blend`
  (objects, triangles, vertices, lights, materials, metallic materials,
  resolution). The API freezes it on each job (`jobs.scene_features`, migration
  0004) and returns it from `GET /scenes`.
- **Resolution setting.** `resolution_pct` (10–100%, default 100) from the API to
  Blender, plus a Resolution choice in the New job form (migration 0005). Added
  because geometry turned out to barely matter (see Learned).
- **CPU sharing per attempt.** While a frame renders, the worker samples every 3 s
  how many frames are rendering at once (JetStream "ack pending"; on GKE capped
  by the worker pods on its node) and sends the mean with "done"
  (`attempts.sharing_workers`). On kind, `CPU_SHARING_SCOPE=cluster`.
- **`make sweep`**: 20 scenes (complexity 1–10 × 2 seeds) × samples 8–64 ×
  resolution 25/50/100%, 3 frames per job, in waves of 1–12 jobs so the load varies.
  These are ordinary jobs through the normal farm.
- **`make dataset`**: `ml/data/renders.csv`, one row per kept frame: features known
  before rendering + wall and CPU seconds. Committed as a snapshot.
- API and worker 0.8.0, UI 0.2.0. ADR 0011.

### Verified
- 684 frames from 228 jobs, 20 scenes (the sweep was stopped at ~94% when the
  session restarted; every submitted job finished). sha256 `f50ff8b587b9`.
- A 25% job renders 160×90 PNGs; the form submits a resolution; `make e2e` passes.
- Seconds per sample: 0.20 at 25%, 0.32 at 50%, 0.87 at 100% resolution. CPU sharing
  ranges 1–6 frames at once.
- 24 API tests pass (2 new: features read next to the scene; a scene without
  features still renders).

### Learned
- **Geometry barely matters for Cycles here.** Complexity 1 → 10 (98 → 2.5 M
  triangles) took a frame from 7 s to 13 s; samples and pixels dominate. A
  dataset that only varied complexity would have taught the model almost nothing.
- **Measure what competes, not what exists.** The first sharing feature counted
  running worker pods. KEDA keeps idle pods for 60 s, so 564 of 743 frames said
  "6" even when rendering alone. Those values were set to NULL and the sweep run
  again with in-flight frames from JetStream.
- **Fixed cost per frame.** 25% resolution has 1/16 of the pixels but only
  ~1/4.5 of the time: Blender start-up, scene load and upload don't shrink. The
  model has to learn that intercept.

### Next
ML-2: MLflow in the cluster, training as a Kubernetes Job, baseline vs gradient
boosting, and a gate that promotes a model only if it wins on unseen scenes.

---

## ML-2: Render-time model, training and MLflow (2026-12-14)

### Built
- **MLflow in the cluster** (`infra/k8s/ml/mlflow.yaml`): a `mlflow` database in
  our Postgres (CloudNativePG `Database`), model files in `s3://mlflow` (SeaweedFS),
  served through MLflow. A NetworkPolicy lets in only pods labelled
  `reelfarm.io/mlflow-client`. `make mlflow` opens the UI.
- **`ml/` package and the `reelfarm-ml:0.1.0` image**: one image for the MLflow server,
  training and (ML-3) the predictor.
  `reelfarm_ml/data.py` is the one place that builds model inputs;
  `make dataset` uses it too.
- **`make train`**: a Kubernetes Job (`jobs/train.yaml`) that reads Postgres, trains
  HistGradientBoosting on log(seconds), and logs parameters, the dataset, CV and test
  metrics and the model, then registers a version.
- **Gate**: `@champion` only if it beats the baseline and the current champion
  on 5 held-out scenes that no model trains on.
- CI runs the ML tests (5: features, the stable split, promote then refuse a tie).

### Verified
- `make train` in the cluster: 516 train rows, 168 test rows on 5 unseen scenes.
  CV MAPE 12.5% ± 1.7%; baseline 14.9%; model **10.9%** (MAE 1.3 s) → v1 `@champion`.
- In tests, a second identical run gets "gate failed" and the alias stays on v1.
- Model files are in `s3://mlflow`; the registry is in Postgres; the UI shows v1
  `@champion` with its gate tags.
- The API pod (no client label) can't reach MLflow; a port-forward can.

### Learned
- **MLflow 3 is not small.** The server starts ~8 background job workers for GenAI
  features (~250 MB each) and was OOM-killed at 1 GiB.
  `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false` brings it down to ~0.5 GB.
- **MLflow checks the Host header** (against DNS rebinding). Kubernetes probes use
  the pod IP, so they got 403 and the pod kept restarting: the probes now send
  `Host: localhost:5000`.
- **SQLAlchemy 2.1 defaults to psycopg 3** for `postgresql://`; we name the driver
  (`postgresql+psycopg2://`).
- **skops instead of pickle.** MLflow now saves scikit-learn models in a safe format
  and asks you to trust tree types by name. We trust exactly one.
- **The baseline is strong.** Seconds ∝ samples × pixels already gets within 15%;
  the model's gain (to 11%) comes from sharing, the fixed per-frame cost and scene
  facts. Saying this honestly is part of the result.

### Next
ML-3: a predictor service that loads `@champion`, an estimate in the New job form,
and prediction error in Prometheus/Grafana.

---

## ML-3: Render-time model, serving and monitoring (2026-12-15)

### Built
- **Predictor** (`ml/reelfarm_ml/serve.py`, `infra/k8s/ml/predictor.yaml`): FastAPI
  serving `render-time@champion`. Every 30 s it checks the alias and swaps models
  only after a full load and a warm-up prediction. It isn't ready without a model.
  Only the API and Prometheus may call it.
- **API 0.9.1** `POST /estimate`: seconds per frame from the predictor, turned into
  workers, wall time and cost (spot vs on-demand, the same cost model as real
  attempts). Every job stores its estimate and model version (migration 0006).
  An estimate never blocks a job (3 s timeout).
- **Drift monitoring**: when a job finishes, |actual − predicted| / actual and
  actual / predicted go to Prometheus, labelled by model version. A new Grafana
  row shows the model served, jobs judged, mean error, bias, failed estimates,
  predictor latency, and error over time.
- **UI 0.3.0**: the New job form shows the estimate as you type (debounced); the job
  page shows "Estimated X … took Y (±%)". `make e2e` checks both.

### Verified
- `/estimate` for 12 frames of demo-c3: 16 samples ~38 s, $0.0015 spot / $0.0026
  on-demand; 64 samples ~3.7× the compute; 25% resolution much cheaper.
- `make e2e` passes with the estimate box and the estimate-vs-actual line.
- **Drift, caught and fixed with the loop:** 12 fresh jobs ran ~27% faster than v1
  predicted (actual/predicted 0.73, mean error 39%). At the same CPU sharing,
  frames now took 9.9 s vs 15.7 s during the training sweep: the laptop was busier
  then, which the cluster can't see. `make train` with the new rows → v2 (10.9%
  vs v1's 12.0% on unseen scenes) → `@champion`. The predictor switched to v2 within
  30 s, no redeploy. The next 12 jobs: mean error **23%** (actual/predicted 0.83).
- Under full render load, 14/15 estimates answered in ~0.2 s. The one failure
  was the first predict after a restart (cold, > 3 s), hence the warm-up.
- Prometheus agrees with the database: error by model v1 0.44, v2 0.23.

### Learned
- **Monitoring found what offline metrics couldn't.** On held-out scenes the
  model was 11% off. In production it was 39% off, because the machine changed.
  Both numbers are true; only the second tells you to retrain.
- **Drift needs enough new data.** ~190 new frames against ~690 old ones moved the
  error from 39% to 23%, not to 11%. Weighting recent rows, or a feature for load
  outside the cluster (host CPU), would close the gap.
- **The predictor shares the CPU with renders.** With 0.1 CPU requested, it was
  starved and estimates timed out. CPU requests matter for latency, not only for
  scheduling.
- **One feature function for training and serving** (`data.model_inputs`) meant
  zero skew bugs between the two.

### Next
Use the estimate to pick spot or on-demand per job for a deadline; host-load
feature; scheduled retraining (a CronJob running `make train`'s Job).

