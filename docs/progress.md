# Progress

| # | Phase | Status |
|---|---|---|
| 0 | Setup | ✅ done 2026-12-13 |
| 1 | One frame | ✅ done 2026-12-13 |
| 2 | Jobs and queue | ⚪ |
| 3 | Scale to zero | ⚪ |
| 4 | Chaos | ⚪ |
| 5 | Observability | ⚪ |
| 6 | Cost and carbon | ⚪ |
| 7 | Dashboard | ⚪ |
| 8 | GKE | ⚪ |
| 9 | Polish | ⚪ |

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
  script uses it to copy frames out. Phase 2+ will add a NetworkPolicy so only
  S3 (with keys) is reachable from other pods.
- Scene name, frame and job id are fixed in the Job manifest. Phase 2 replaces
  this with the API + queue.

### Next
Phase 2: the Job API (FastAPI + Postgres) splits a job into frames and puts
them on NATS JetStream. A fixed set of workers renders all of them.
