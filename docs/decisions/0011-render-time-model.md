# 0011: Render-time model: data, training, serving

- **Status:** accepted. ML-1 (data) done; ML-2 (training) and ML-3 (serving) planned.
- **Date:** 2026-12-14

## Context

Before a job runs, we want to tell the user how long it will take and what it
will cost (and, later, choose spot or on-demand to meet a deadline). That needs a model
that predicts render time. The farm already records every frame; we need data
with enough variety, and an MLOps setup around the model: tracking, a gate
before promotion, serving, and monitoring.

## Decisions

### Predict seconds per frame (ML-1)
One training row per kept frame. Job time and cost come from the sum, using the
cost model (ADR 0008). *Rejected:* predicting job totals: one row per job is
far too little data.

**Features, all known before rendering:**
- **Scene facts.** `generate.py` writes `<scene>.json` (objects, triangles,
  vertices, lights, materials, metallic materials, resolution); the API freezes
  it on the job (`jobs.scene_features`), so a row keeps the facts it was rendered
  with.
- **Job settings.** Samples, and a new **resolution** setting (`resolution_pct`,
  25–100%) that the user picks in the UI.
- **Frame position** in the camera orbit (views differ).
- **CPU sharing:** how many frames are rendering at the same time, sampled every 3 s
  while rendering (`attempts.sharing_workers`): JetStream's "ack pending" count.
  On kind that is the right scope, because all kind "nodes" share one machine. On GKE
  (`CPU_SHARING_SCOPE=node`) it is capped by the worker pods on our node. At
  prediction time we plug in the expected concurrency.
  *First version, discarded:* counting running worker pods. KEDA keeps idle pods
  for 60 s, so 564 of 743 sweep frames said "6" even when rendering alone. Those
  values were set to NULL and the sweep was run again.

**Why resolution was added.** The first trial showed that geometry barely
matters for Cycles at this size: complexity 1 → 10 (98 → 2.5 M triangles) only
took a frame from 7 s to 13 s, while samples and CPU sharing dominated. Without
another real knob the model would only learn "time ∝ samples".

### Data from a sweep through the normal farm (ML-1)
`make sweep`: 20 scenes (complexity 1–10 × 2 seeds) × samples 8/16/32/64 ×
resolution 25/50/100%, 3 frames each (720 frames), submitted in waves of 1–12
jobs so CPU sharing varies. A fixed seed gives the same plan. The jobs are ordinary
jobs, so the data path is the production path. `make dataset` exports
`ml/data/renders.csv` (committed as a snapshot, with its sha256 logged).
*Rejected:* synthetic data (not credible).

### Training and tracking (ML-2, planned)
MLflow, self-hosted in the cluster: runs in our Postgres, models in our object
storage. scikit-learn gradient boosting, against a baseline (∝ samples × pixels).
Training runs as a Kubernetes Job (`make train`). **Gate:** a model becomes the
`champion` only if it beats the current one on held-out **scenes** it never saw
(split by scene, not by row, so it can't memorise a scene).
*Rejected:* Weights & Biases (SaaS, needs an account); Kubeflow/Argo (too heavy).

### Serving and monitoring (ML-3, planned)
A small `predictor` service (FastAPI) loads the `champion` from MLflow and runs as its
own Deployment. The New job form shows the estimate (time, spot vs on-demand
cost). After each job, prediction error goes to Prometheus and Grafana, to see drift.
*Rejected:* KServe (needs Knative/Istio); the model inside the API (couples
model and app releases).

## Consequences

- Migrations 0004 and 0005; API and worker 0.8.0, UI 0.2.0.
- Workers may list pods in their namespace (a Role), to count CPU sharing.
- Old jobs have no features and are left out of training.
