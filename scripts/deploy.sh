#!/usr/bin/env bash
# Build the API, worker and UI images, load them into kind, and (re)deploy them.
set -euo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm
API_IMAGE=reelfarm-api:0.6.0
WORKER_IMAGE=reelfarm-worker:0.6.0
UI_IMAGE=reelfarm-ui:0.1.0

docker build -q -t "$API_IMAGE" api/
docker build -q -t "$WORKER_IMAGE" worker/
docker build -q -t "$UI_IMAGE" ui/
kind load docker-image "$API_IMAGE" "$UI_IMAGE" --name reelfarm --nodes reelfarm-worker
kind load docker-image "$WORKER_IMAGE" --name reelfarm --nodes reelfarm-worker,reelfarm-worker2,reelfarm-worker3

kubectl apply -f infra/k8s/storage/networkpolicy.yaml
kubectl apply -f infra/k8s/api/ -f infra/k8s/worker/ -f infra/k8s/ui/ -f infra/k8s/monitoring/
# Same tag, new build: restart so pods pick up the new image.
kubectl -n "$NS" rollout restart deploy/api deploy/worker deploy/ui
kubectl -n "$NS" rollout status deploy/api --timeout=300s
kubectl -n "$NS" rollout status deploy/worker --timeout=300s
kubectl -n "$NS" rollout status deploy/ui --timeout=300s
