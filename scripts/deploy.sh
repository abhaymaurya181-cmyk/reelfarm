#!/usr/bin/env bash
# Build the API, worker and UI images, load them into kind, and (re)deploy them
# with the kind overlay (infra/overlays/kind). GKE: scripts/gke-up.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm
API_IMAGE=reelfarm-api:0.9.1
WORKER_IMAGE=reelfarm-worker:0.8.0
UI_IMAGE=reelfarm-ui:0.3.0
ML_IMAGE=reelfarm-ml:0.2.1  # MLflow, training, predictor (ADR 0011)

docker build -q -t "$API_IMAGE" api/
docker build -q -t "$WORKER_IMAGE" worker/
docker build -q -t "$UI_IMAGE" ui/
docker build -q -t "$ML_IMAGE" ml/
kind load docker-image "$API_IMAGE" "$UI_IMAGE" "$ML_IMAGE" --name reelfarm --nodes reelfarm-worker
kind load docker-image "$WORKER_IMAGE" --name reelfarm --nodes reelfarm-worker,reelfarm-worker2,reelfarm-worker3

kubectl apply -k infra/overlays/kind
# Same tag, new build: restart so pods pick up the new image.
kubectl -n "$NS" rollout restart deploy/api deploy/worker deploy/ui deploy/predictor
kubectl -n "$NS" rollout status deploy/api --timeout=300s
kubectl -n "$NS" rollout status deploy/worker --timeout=300s
kubectl -n "$NS" rollout status deploy/ui --timeout=300s
kubectl -n "$NS" rollout status deploy/mlflow --timeout=300s
kubectl -n "$NS" rollout status deploy/predictor --timeout=300s
