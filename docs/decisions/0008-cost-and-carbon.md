# 0008: Cost and carbon per frame

- **Status:** accepted
- **Date:** 2026-12-14

## Context

The plan promises "what did this shot cost, and how much CO2?". Phases 2–4
already record every attempt: where it ran, wall and CPU time. Phase 6 turns
that into dollars and grams. Formulas and sources are in `docs/METHODOLOGY.md`.

## Decisions

### Our own calculation in the API, stored per attempt
The API prices each attempt when its `done`/`failed` event arrives, in the same
transaction that records it. Results go into new `attempts` columns. Killed
attempts (no event) are estimated when `GET /jobs/{id}/cost` is called.
- Exact per frame, and it reuses the "exactly-once result" path we already
  trust (idempotent upsert per attempt; metrics counted after commit).
- *Rejected:* OpenCost. It is the standard tool, but it stops at the pod, and
  one pod renders many frames. We would still need our own per-frame step.
  It could later cross-check totals.

### Pinned price and carbon numbers (`costmodel.toml`)
GCP list prices for e2-standard-4 in asia-south1 (spot and on-demand), CCF power
coefficients, and Google's per-region grid intensity, all with a date.
- The same job always gives the same answer, and the numbers are reviewed in
  git like any other config.
- *Rejected:* the Cloud Billing Catalog API (needs GCP credentials and the
  network, and results change between runs); Electricity Maps live intensity (API
  key, results change); Kepler eBPF energy (inside kind's VMs it only estimates
  too, and it is heavy).

### Pay for what you reserve
cost = (CPU request × vCPU price + memory request × GB price) × wall time. The
same split as GKE cost allocation. Idle but reserved CPU is paid for, and CPU
utilization only changes energy, not cost.

### Workers read their own node's labels
The downward API cannot expose node labels. Each worker does one read-only
`GET /api/v1/nodes/<own node>` at start-up (ServiceAccount `worker`,
ClusterRole `get nodes`). Labels are GKE's own (`cloud.google.com/gke-spot`,
`node.kubernetes.io/instance-type`, `topology.kubernetes.io/region`), copied on
kind, so it works the same on GKE. If the lookup fails, the API prices the frame
as on-demand (never under-reported).
- *Rejected:* the API looking up nodes (it would need cluster access, and it
  does not know a pod's node until the first event anyway); a hard-coded pool env
  var (wrong the moment a worker lands on another pool).

## Consequences

- `GET /jobs/{id}/cost`, `make cost`, 8 Grafana panels, 4 Prometheus counters
  labelled by `pool` (and `result` = kept/wasted). No job IDs in labels.
- Killed-worker cost appears only in the per-job report, not in Prometheus.
- Changing `costmodel.toml` only affects new attempts. Old rows keep their price.
- Render cost only: no disks, network, control plane or the stateful on-demand node.
