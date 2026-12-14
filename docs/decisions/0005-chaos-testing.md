# 0005: Chaos testing

- **Status:** accepted
- **Date:** 2026-12-14

## Context

Phases 2–3 built retries, heartbeats, max attempts and a gentle stop. Phase 4
proves they hold up when pods, nodes and the API die mid-job.

## Decisions

### Our own `chaos.sh`, not a chaos framework
Each kind node is a Docker container, so `docker stop` / `docker kill` on it is
a real node failure. The script runs each scenario, then a checker prints PASS
or FAIL.
- *Deferred:* Chaos Mesh (CRDs + dashboard). Useful later for network faults
  (latency, packet loss), which a script cannot easily do. It cannot stop a
  kind node, and its images are heavy for our network.
- *Rejected:* LitmusChaos (even heavier).

### At-least-once work, exactly-once result
JetStream delivers each frame at least once. If a node dies after the upload
but before the ack, the frame is rendered again. We do not try to stop that
(locks or leases add parts and still cannot guarantee it). Instead:
- the output key is fixed per frame, so a second render overwrites the first;
- "done" is final in the database;
- every delivery is stored in a new `attempts` table, so the cost of chaos is
  visible: **wasted render seconds** per job.

The checker proves: every frame done, exactly one PNG per frame, and reports
extra attempts and wasted seconds.

### Workers behave like GKE spot
- `terminationGracePeriodSeconds: 25`. GKE gives a spot node about 30 s before
  it goes away, so the worker must fit inside that. Longer frames rely on
  redelivery.
- Tolerations `node.kubernetes.io/not-ready` and `unreachable` for 30 s (the
  default is 300 s). A dead node's workers are replaced after 30 s, not 5 min.

## Scenarios

| # | Break | Like | Expect |
|---|---|---|---|
| 1 | SIGKILL a worker mid-frame | OOM kill, crash | frame back after ack wait (30 s) |
| 2 | taint + drain (25 s grace) + `docker stop` a spot node | GKE spot preemption | running frames finish; new pods on the other spot node |
| 3 | `docker kill` a spot node | hardware failure | frames redelivered; job finishes on the other node |
| 4 | delete the API pod mid-job | API crash / redeploy | events wait in `EVENTS`; DB catches up |
| 5 | job with a missing scene | bad input | 5 attempts, then frame and job failed |
