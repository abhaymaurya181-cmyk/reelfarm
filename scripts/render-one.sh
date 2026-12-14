#!/usr/bin/env bash
# Phase 1 demo: build the worker image, make a scene, render one frame on a
# spot node, and copy the PNG to ./output/.
set -euo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm
IMAGE=reelfarm-worker:0.8.0

echo "==> Building $IMAGE"
docker build -t "$IMAGE" worker/

echo "==> Loading image into kind (worker nodes only)"
kind load docker-image "$IMAGE" --name reelfarm \
  --nodes reelfarm-worker,reelfarm-worker2,reelfarm-worker3

run_job() {  # run_job <name> <manifest>
  kubectl -n "$NS" delete job "$1" --ignore-not-found --wait=true >/dev/null
  kubectl apply -f "$2" >/dev/null
  echo "==> Job $1 started, waiting..."
  # Stop on success OR failure (kubectl wait can only watch one condition).
  for _ in $(seq 1 120); do
    if [[ "$(kubectl -n "$NS" get job "$1" -o jsonpath='{.status.conditions[?(@.type=="Complete")].status}')" == True ]]; then
      kubectl -n "$NS" logs "job/$1" | grep '"event"'
      return 0
    fi
    if [[ "$(kubectl -n "$NS" get job "$1" -o jsonpath='{.status.conditions[?(@.type=="Failed")].status}')" == True ]]; then
      echo "Job $1 failed:"; kubectl -n "$NS" logs "job/$1" --tail=20 || true
      exit 1
    fi
    sleep 5
  done
  echo "Job $1 timed out after 10 minutes"; exit 1
}

# The jobs read the storage ConfigMap and the worker ServiceAccount from the kind overlay.
kubectl apply -k infra/overlays/kind >/dev/null
run_job make-scene infra/k8s/jobs/make-scene.yaml
run_job render-frame infra/k8s/jobs/render-frame.yaml

echo "==> Render pod ran on:"
kubectl -n "$NS" get pods -l job-name=render-frame \
  -o custom-columns=POD:.metadata.name,NODE:.spec.nodeName,STATUS:.status.phase

mkdir -p output
kubectl -n "$NS" exec deploy/seaweedfs -- \
  wget -qO- http://127.0.0.1:8888/buckets/frames/jobs/phase1-demo/frame_0001.png > output/frame_0001.png
kubectl -n "$NS" exec deploy/seaweedfs -- \
  wget -qO- http://127.0.0.1:8888/buckets/frames/jobs/phase1-demo/frame_0001.json > output/frame_0001.json
echo "==> Saved output/frame_0001.png and output/frame_0001.json"
