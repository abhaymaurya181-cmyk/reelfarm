#!/usr/bin/env bash
# Phase 8: ReelFarm on GKE.
#   1. Terraform: network, GKE (on-demand pool + spot pool 0..3), Artifact
#      Registry, GCS buckets, Workload Identity bindings, CI identity, budget.
#   2. The same platform as kind (scripts/platform-up.sh).
#   3. Our apps from the gke overlay, using images CI pushed for this commit.
# Needs: scripts/gcp-bootstrap.sh done once, and CI to have built IMAGE_TAG.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gcp-env.sh
: "${GCP_PROJECT_ID:?run scripts/gcp-bootstrap.sh first}"
NS=reelfarm
IMAGE_TAG=${IMAGE_TAG:-$(git rev-parse HEAD)}

# Terraform's Google provider uses this token (the reelfarm gcloud account).
export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)
TF="terraform -chdir=infra/terraform"
$TF init -input=false -reconfigure -backend-config="bucket=$GCP_PROJECT_ID-tfstate" >/dev/null
$TF apply -input=false -auto-approve
REGISTRY=$($TF output -raw registry)

./scripts/gke-kubeconfig.sh
export KUBECONFIG="$GKE_KUBECONFIG"
kubectl get nodes -L reelfarm.io/pool,node.kubernetes.io/instance-type,topology.kubernetes.io/region

echo "==> Platform (monitoring, tracing, NATS, CloudNativePG, KEDA, Postgres)"
./scripts/platform-up.sh

echo "==> Waiting for CI images $REGISTRY/*:$IMAGE_TAG"
for img in api worker ui; do
  until gcloud artifacts docker images describe "$REGISTRY/reelfarm-$img:$IMAGE_TAG" >/dev/null 2>&1; do
    echo "   reelfarm-$img:$IMAGE_TAG not pushed yet (is CI running?)"; sleep 20
  done
done

echo "==> ReelFarm apps (gke overlay)"
render() {  # fill in the project-specific values of the gke overlay
  sed -e "s#REGISTRY#$REGISTRY#g" -e "s#IMAGE_TAG#$IMAGE_TAG#g" -e "s#PROJECT_ID#$GCP_PROJECT_ID#g"
}
kubectl kustomize infra/overlays/gke | render | kubectl apply -f -
kubectl -n "$NS" rollout status deploy/api --timeout=300s
kubectl -n "$NS" rollout status deploy/ui --timeout=300s

# The demo scene: generated once by the worker image, written to GCS.
if ! gcloud storage ls "gs://$GCP_PROJECT_ID-scenes/demo-c3.blend" >/dev/null 2>&1; then
  echo "==> Making the demo scene"
  kubectl -n "$NS" delete job make-scene --ignore-not-found --wait=true >/dev/null
  sed "s#image: reelfarm-worker:.*#image: $REGISTRY/reelfarm-worker:$IMAGE_TAG#" infra/k8s/jobs/make-scene.yaml \
    | kubectl apply -f -
  kubectl -n "$NS" wait --for=condition=complete job/make-scene --timeout=600s
fi

echo
echo "ReelFarm is up on GKE ($GCP_PROJECT_ID). Try:"
echo "  make gke-submit     # a 12-frame job; watch spot nodes scale 0 -> N -> 0"
echo "  make gke-ui         # web UI on http://localhost:3001"
echo "  make gke-grafana    # Grafana on http://localhost:3000"
echo "  make gke-down       # destroy everything Terraform made"
