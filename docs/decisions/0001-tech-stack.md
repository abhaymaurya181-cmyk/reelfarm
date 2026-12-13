# 0001: Core tech stack

- **Status:** accepted
- **Date:** 2026-12-13

## Context

We need a render farm that scales to zero on queue length, survives spot nodes
dying mid-render, runs locally for free and then on GKE with Terraform.

## Decisions

### Queue: NATS JetStream
A worker takes a frame and must **ack** it when done. If the pod dies before it
acks, JetStream redelivers the frame after a timeout. That is exactly the
spot-interruption story, built in.
- *Rejected:* Redis Streams (we would write the reclaim-from-dead-worker logic
  ourselves); Postgres as a queue with `SKIP LOCKED` (fewest parts, but a weaker
  event-driven story).

### Autoscaling: KEDA
Like HPA, but it reads the queue length instead of CPU, and it can scale to zero.
- *Deferred:* a custom Go operator with a `RenderJob` CRD (like Juno FX). More
  impressive but much more work. Stretch goal after the core works.

### Local cluster: kind
Each node is a Docker container, so the chaos script can `docker stop` a node.
- *Rejected:* k3d (fine, no real advantage here); minikube (weaker multi-node).

### Object storage: S3 API, SeaweedFS locally, GCS on GKE
Code talks S3 only, so storage can be swapped.
- *Rejected:* MinIO. Its community edition stopped shipping images in Oct 2025
  and the repo was archived in Feb 2026; known CVEs stay unpatched.
- *Considered:* Garage (lighter, but AGPL and needs a manual cluster-layout step).

### Cost and carbon: our own per-frame calculation
- Cost = CPU-seconds × machine price (spot or on-demand).
- CO2 = CPU-seconds × watts per vCPU × PUE × the region's grid carbon intensity.
- Cross-check cost with OpenCost. Kepler (eBPF energy metering) can't read real
  power inside kind, so we don't fake it. Limits go in `METHODOLOGY.md`.

### Cloud: GKE Standard with a spot node pool (min 0)
- *Rejected:* GKE Autopilot. It hides nodes, so the "kill a node" demo is not possible.
- One small system node is always on, so we `terraform destroy` after demos.

### Settled defaults
Python 3.12 + FastAPI, Postgres, Next.js + TypeScript (SSE for live progress),
kube-prometheus-stack + OpenTelemetry, Helm, GitHub Actions, Terraform, Kyverno.

## Consequences

- Three stateful parts (NATS, Postgres, storage). They run on the on-demand node.
- Local nodes copy GKE spot labels and taints, so manifests are the same in both places.
