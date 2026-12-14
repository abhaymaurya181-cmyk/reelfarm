# 0003: Queue, database and job API

- **Status:** accepted
- **Date:** 2026-12-13

## Context

Phase 2 turns "render one frame" into "render a job": an API splits a job into
frames, queues them, and long-running workers render them.

## Decisions

### NATS installed with the official Helm chart
Chart `nats` 2.15.3 (NATS 2.15.3) with JetStream on a file-backed volume,
pinned to the on-demand node.
- *Rejected:* our own manifests (we would own every upgrade and config detail).

### Postgres run by CloudNativePG
Operator chart `cloudnative-pg` 0.30.0 (CNPG 1.31.0). We declare a `Cluster`
resource; the operator runs Postgres, its credentials Secret and (later)
failover and backups. Same model as Kyverno watching policies.
- *Rejected:* a plain StatefulSet (no failover or backups unless we build them);
  the Bitnami chart (free images moved behind a paywall in 2025).
- On GKE Postgres stays in the cluster. Cloud SQL never scales to zero.

### Workers report through NATS; only the API writes to Postgres
Workers publish `frame started / done / failed` events. The API consumes them
and updates the database.
- One writer to the database; workers hold no database credentials.
- The same event stream will feed the dashboard's live progress (Phase 7).
- *Rejected:* workers writing to Postgres directly.

### Workers are a Deployment that pulls from a JetStream work queue
- The `FRAMES` stream uses work-queue retention: each frame goes to one worker.
- `ack_wait` is 30 s. While rendering, a worker sends "in progress" every 10 s
  to reset the timer. If a worker dies, the frame is redelivered within ~30 s,
  whatever the render time.
- Scale-down (Phase 3) and spot interruption (Phase 4) both arrive as SIGTERM;
  one handler (nak + exit) will cover both.
- *Rejected:* one Kubernetes Job per frame (KEDA ScaledJob): cold start and
  scene download for every frame, and spot still needs SIGTERM handling.

### Database code: SQLAlchemy 2 (async) + Alembic
Versioned migrations, run by an init container before the API starts.
- *Rejected:* SQLModel (thin layer over the same thing), raw psycopg (boilerplate).

### Defaults
- `uv` with a lockfile for the API and the worker.
- Streams are created by the API at startup (idempotent); workers only bind.
- A NetworkPolicy closes the unauthenticated SeaweedFS filer port.

## Consequences

- Event handling must be idempotent: a frame can be delivered more than once,
  so a late "started" must never undo a "done".
- NATS has no auth on the local cluster. To fix before GKE.
