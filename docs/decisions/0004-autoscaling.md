# 0004: Autoscaling workers with KEDA

- **Status:** accepted
- **Date:** 2026-12-14

## Context

Phase 2 runs a fixed 3 workers. They sit idle when the queue is empty and
cannot grow when it is long. Phase 3 makes the worker count follow the queue,
down to zero.

## Decisions

### KEDA, installed with the official Helm chart
Chart `keda` 2.21.1, pinned to the on-demand node. KEDA is like the HPA, but it
reads an outside metric (our queue) and can scale to zero. We write a
`ScaledObject`; KEDA creates and drives an HPA for us.

### Scale the Phase 2 Deployment, with a gentle stop
A `ScaledObject` changes `replicas` on the `worker` Deployment. On SIGTERM a
worker stops fetching, finishes the frame it has, uploads, acks, and exits.
`terminationGracePeriodSeconds` gives it time (a frame takes about 10 s; 25 s since Phase 4, see ADR 0005).
- The same SIGTERM handling covers GKE spot preemption (about 30 s notice),
  which Phase 4 tests.
- Redelivery after `ack_wait` is still the safety net if a pod dies hard.
- *Rejected:* `ScaledJob` (one Job per batch, pod exits when the queue is
  empty). Scale-down can never cut a render, but every pod pays Blender start-up
  again, it needs exit-when-empty logic, and it is harder to cap. Worth it for
  renders that take hours, not for 10 s frames.
- *Rejected:* plain HPA on CPU (cannot reach zero, does not see the queue).

### KEDA's built-in `nats-jetstream` scaler
It reads the consumer's lag from the NATS monitoring port (8222), which is
already on. Nothing new to run. The port is only on the `nats-headless`
Service, so the scaler points there.
- *Rejected:* Prometheus scaler (Prometheus arrives in Phase 5); our own
  `metrics-api` endpoint (extra code, no gain).

### Numbers (local)
| Setting | Value | Why |
|---|---|---|
| `lagThreshold` | 5 | one worker per 5 waiting frames |
| `minReplicaCount` | 0 | scale to zero |
| `maxReplicaCount` | 6 | 2 CPUs each on a 12-core laptop |
| `pollingInterval` | 5 s | quick start for demos |
| `cooldownPeriod` | 60 s | idle time before going to zero |

On GKE `maxReplicaCount` and the node pool size go up together.
