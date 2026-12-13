# Progress

| # | Phase | Status |
|---|---|---|
| 0 | Setup | ✅ done 2026-12-13 |
| 1 | One frame | ⚪ |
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
  size, a 5 GiB disk fits zero volumes and writes fail. So we use 512 MB.
- `kubectl taint node/<name>` fails; `kubectl taint nodes -l <selector>` works
  and taints every matching node in one call.

### Next
Phase 1: build a Blender worker image and render one frame of a sample scene as
a Kubernetes Job, saving the PNG to the `frames` bucket.
