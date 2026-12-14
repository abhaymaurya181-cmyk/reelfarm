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
kubectl apply -f infra/k8s/storage/
kubectl -n "$NS" rollout status deploy/seaweedfs --timeout=180s

# 5. Buckets: scenes (inputs) and frames (rendered output)
for bucket in scenes frames; do
  echo "s3.bucket.create -name $bucket" \
    | kubectl -n "$NS" exec -i deploy/seaweedfs -- weed shell -master=localhost:9333 >/dev/null 2>&1 || true
done
echo "s3.bucket.list" | kubectl -n "$NS" exec -i deploy/seaweedfs -- weed shell -master=localhost:9333

# 6. Monitoring first: the charts below create PodMonitors, which need its CRDs.
command -v helm >/dev/null || { echo "Missing: helm"; exit 1; }
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n monitoring create secret generic grafana-admin \
  --from-literal=admin-user=admin --from-literal=admin-password="$GRAFANA_ADMIN_PASSWORD" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
helm upgrade --install monitoring prometheus-community/kube-prometheus-stack --version 96.2.1 \
  -n monitoring -f infra/helm/monitoring-values.yaml --wait --timeout 15m
# Traces: Tempo stores them, the OTel Collector receives them from the apps.
helm repo add grafana-community https://grafana-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts >/dev/null 2>&1 || true
helm upgrade --install tempo grafana-community/tempo --version 3.2.2 \
  -n monitoring -f infra/helm/tempo-values.yaml --wait --timeout 10m
helm upgrade --install otel-collector open-telemetry/opentelemetry-collector --version 0.184.3 \
  -n monitoring -f infra/helm/otel-collector-values.yaml --wait --timeout 10m
kubectl apply -f infra/k8s/monitoring/

# 7. Queue (NATS JetStream), database (CloudNativePG + a Postgres cluster), autoscaler (KEDA)
helm repo add nats https://nats-io.github.io/k8s/helm/charts/ >/dev/null 2>&1 || true
helm repo add cnpg https://cloudnative-pg.github.io/charts >/dev/null 2>&1 || true
helm repo add kedacore https://kedacore.github.io/charts >/dev/null 2>&1 || true
helm upgrade --install nats nats/nats --version 2.15.3 -n "$NS" \
  -f infra/helm/nats-values.yaml --wait --timeout 10m
helm upgrade --install cnpg cnpg/cloudnative-pg --version 0.30.0 -n cnpg-system --create-namespace \
  -f infra/helm/cnpg-values.yaml --wait --timeout 10m
helm upgrade --install keda kedacore/keda --version 2.21.1 -n keda --create-namespace \
  -f infra/helm/keda-values.yaml --wait --timeout 10m
kubectl apply -f infra/k8s/postgres/cluster.yaml
echo "Waiting for Postgres..."
kubectl -n "$NS" wait --for=condition=Ready cluster/reelfarm-db --timeout=600s

echo
echo "Ready. Grafana: make grafana (user admin, password GRAFANA_ADMIN_PASSWORD in .env)"
echo "Reach S3 from your laptop with:"
echo "  kubectl -n $NS port-forward svc/seaweedfs 8333:8333"
