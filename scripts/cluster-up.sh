#!/usr/bin/env bash
# Create the local kind cluster and install object storage. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=reelfarm
NS=reelfarm

for tool in docker kind kubectl; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool (see docs/progress.md, Phase 0)"; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Docker is not running. Try: sudo systemctl start docker"; exit 1; }

# 1. Cluster
if kind get clusters | grep -qx "$CLUSTER"; then
  echo "Cluster '$CLUSTER' already exists."
else
  kind create cluster --config infra/kind/cluster.yaml
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

# 2. Spot nodes only accept pods that tolerate spot (same taint we will use on GKE)
kubectl taint nodes -l cloud.google.com/gke-spot=true \
  cloud.google.com/gke-spot=true:NoSchedule --overwrite >/dev/null
# GKE sets the region label itself; on kind we pretend to be in Mumbai (Phase 6 pricing)
kubectl label nodes -l node.kubernetes.io/instance-type \
  topology.kubernetes.io/region=asia-south1 --overwrite >/dev/null

# 3. Local dev credentials (generated once, kept in gitignored .env)
if [[ ! -f .env ]]; then
  cp .env.example .env
  sed -i "s|^S3_ACCESS_KEY=.*|S3_ACCESS_KEY=reelfarm-$(openssl rand -hex 4)|" .env
  sed -i "s|^S3_SECRET_KEY=.*|S3_SECRET_KEY=$(openssl rand -hex 20)|" .env
  echo "Wrote local dev credentials to .env"
fi
# Added in Phase 5: older .env files may not have it yet.
grep -q '^GRAFANA_ADMIN_PASSWORD=.' .env || {
  sed -i '/^GRAFANA_ADMIN_PASSWORD=/d' .env
  echo "GRAFANA_ADMIN_PASSWORD=$(openssl rand -hex 12)" >> .env
}
set -a; source .env; set +a

# 4. Storage
kubectl apply -f infra/k8s/namespace.yaml
kubectl -n "$NS" create secret generic seaweedfs-s3-config \
  --from-literal=s3.json="{\"identities\":[{\"name\":\"reelfarm\",\"credentials\":[{\"accessKey\":\"$S3_ACCESS_KEY\",\"secretKey\":\"$S3_SECRET_KEY\"}],\"actions\":[\"Admin\",\"Read\",\"List\",\"Tagging\",\"Write\"]}]}" \
  --dry-run=client -o yaml | kubectl apply -f -
# Workers read the same keys from their own Secret (AWS_* names, as boto3 expects).
kubectl -n "$NS" create secret generic s3-credentials \
  --from-literal=AWS_ACCESS_KEY_ID="$S3_ACCESS_KEY" \
  --from-literal=AWS_SECRET_ACCESS_KEY="$S3_SECRET_KEY" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -k infra/k8s/storage
kubectl -n "$NS" rollout status deploy/seaweedfs --timeout=180s

# 5. Buckets: scenes (inputs), frames (rendered output), mlflow (models, ADR 0011)
for bucket in scenes frames mlflow; do
  echo "s3.bucket.create -name $bucket" \
    | kubectl -n "$NS" exec -i deploy/seaweedfs -- weed shell -master=localhost:9333 >/dev/null 2>&1 || true
done
echo "s3.bucket.list" | kubectl -n "$NS" exec -i deploy/seaweedfs -- weed shell -master=localhost:9333

# 6. Shared platform: monitoring, tracing, NATS, CloudNativePG, KEDA, Postgres
./scripts/platform-up.sh

echo
echo "Ready. Grafana: make grafana (user admin, password GRAFANA_ADMIN_PASSWORD in .env)"
echo "Reach S3 from your laptop with:"
echo "  kubectl -n $NS port-forward svc/seaweedfs 8333:8333"
