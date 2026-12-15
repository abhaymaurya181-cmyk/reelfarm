# 0011: Render-time model: data, training, serving

- **Status:** accepted. Done: ML-1 (data), ML-2 (training), ML-3 (serving).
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

### Training and tracking (ML-2)
**MLflow, self-hosted in the cluster** (`infra/k8s/ml/`): runs, metrics and the
registry in a `mlflow` database in our Postgres (a CloudNativePG `Database`); model
files in `s3://mlflow`, which MLflow serves itself, so clients need no S3 keys.
There is no login, so a NetworkPolicy lets in only pods labelled
`reelfarm.io/mlflow-client`; people use `make mlflow` (a port-forward).
*Rejected:* Weights & Biases (SaaS, needs an account); Kubeflow/Argo (too heavy).

**Training is a Kubernetes Job** (`make train`): it reads rows straight from
Postgres, logs the parameters, the dataset (hash and CSV), cross-validation and
test metrics, and registers a new model version every run.

**Model:** scikit-learn HistGradientBoosting on log(seconds), with
`work = samples × pixels` as a feature (trees can't multiply). The baseline is a
straight line on `work`. Features come from one function (`reelfarm_ml/data.py`)
that training and serving share, so they can't drift apart.

**Gate:** a version becomes `@champion` only if, on **held-out scenes** (a stable
hash puts 5 of 20 scenes aside; no model trains on them), it beats both the
baseline and the current champion (strictly: a tie keeps the old one). Split
by scene, not by row: frames of one scene look alike, and a row split would let
the model memorise scenes. First result: 10.9% MAPE vs 14.9% for the baseline.

**One image** (`reelfarm-ml`, 1.7 GB) for the MLflow server, training and the
predictor: full MLflow is big, and the network is slow, so it is downloaded
once. kind only: GKE would need a GCS artifact store and the image in the registry.

### Serving and monitoring (ML-3)
**A `predictor` service** (FastAPI, same image) serves the model with the
`@champion` alias. Every 30 s it asks MLflow which version that is and swaps in a
new one only after it has fully loaded, so `make train` promoting a model is the
deploy. Until a champion exists it isn't ready, and the API says "no estimate".
Only the API (and Prometheus) may call it.
*Rejected:* KServe (needs Knative or Istio); the model inside the API (couples
model and app releases, and a 1.7 GB image).

**The API turns seconds per frame into a plan** (`POST /estimate`,
`reelfarm_api/estimate.py`):
- workers = min(frames, KEDA's max);
- wall time = scale-up + compute / workers;
- cost = compute priced by the same cost model as real attempts, all-spot vs
  all-on-demand.

The New job form shows it as you type. Every job stores the estimate made at
submit (`predicted_seconds`, `model_version`). **An estimate never blocks a job:**
3 s timeout, and any failure means "no estimate".

**Monitoring in production:** when a job finishes, the API compares the estimate
with what the kept frames took. It records |error| and actual/predicted as
Prometheus histograms labelled by model version, shown in Grafana ("Render-time
model" row). Rising error is drift: retrain.

## Consequences

- Migrations 0004 and 0005; API and worker 0.8.0, UI 0.2.0; ml 0.1.0.
- Workers may list pods in their namespace (a Role), to count CPU sharing.
- Old jobs have no features and are left out of training.
- MLflow 3 starts ~8 background job workers for its GenAI features (~2.7 GB in
  all; it was OOM-killed at 1 GiB). `MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false`
  brings the server to ~0.5 GB.
- The training Job reads the app database with the app user. A read-only role
  would be tighter; it's fine for one local cluster.
