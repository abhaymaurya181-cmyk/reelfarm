#!/usr/bin/env bash
# make train: run one training Job in the cluster and show its result.
set -euo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm
job=$(kubectl create -f infra/k8s/jobs/train.yaml -o name)
echo "started $job"
for _ in $(seq 120); do
  s=$(kubectl -n "$NS" get "$job" -o jsonpath='{.status.succeeded}{.status.failed}')
  [[ -n "$s" ]] && break
  sleep 3
done
kubectl -n "$NS" logs "$job" | grep -v -i "warn\|^\s*$"
[[ "$(kubectl -n "$NS" get "$job" -o jsonpath='{.status.succeeded}')" == "1" ]]
