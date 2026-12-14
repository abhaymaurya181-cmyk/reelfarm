#!/usr/bin/env bash
# The platform under ReelFarm, the same on kind and GKE: monitoring (Prometheus,
# Grafana), traces (Tempo, OTel Collector), NATS JetStream, CloudNativePG + the
# Postgres cluster, and KEDA. Called by cluster-up.sh (kind) and gke-up.sh (GKE).
# Expects the current kubectl context to be the target cluster, and .env loaded
# (GRAFANA_ADMIN_PASSWORD).
set -euo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm
: "${GRAFANA_ADMIN_PASSWORD:?load .env first}"
kubectl apply -f infra/k8s/namespace.yaml >/dev/null

# Monitoring first: the charts below create PodMonitors, which need its CRDs.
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

# Queue (NATS JetStream), database (CloudNativePG + a Postgres cluster), autoscaler (KEDA)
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

