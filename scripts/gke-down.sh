#!/usr/bin/env bash
# Destroy everything Terraform made (cluster, node pools, registry, buckets,
# identities, budget) and stop CI from pushing. The project itself and its
# Terraform state bucket stay; `scripts/gcp-delete-project.sh` removes those.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gcp-env.sh
: "${GCP_PROJECT_ID:?nothing to destroy: GCP_PROJECT_ID not set}"

export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)
TF="terraform -chdir=infra/terraform"
$TF init -input=false -reconfigure -backend-config="bucket=$GCP_PROJECT_ID-tfstate" >/dev/null

# Deleting a cluster does NOT delete the disks behind PersistentVolumeClaims:
# they would stay as orphaned, billed disks. Delete the namespaces (and so their
# PVCs) first, and wait until the CSI driver has removed every pvc-* disk.
if [[ -f "$GKE_KUBECONFIG" ]] && KUBECONFIG=$GKE_KUBECONFIG kubectl get ns >/dev/null 2>&1; then
  echo "==> Deleting namespaces and their persistent disks"
  KUBECONFIG=$GKE_KUBECONFIG kubectl delete ns reelfarm monitoring --ignore-not-found --wait=true --timeout=10m
  for _ in $(seq 60); do
    [[ -z $(gcloud compute disks list --filter="name~^pvc-" --format="value(name)") ]] && break
    sleep 10
  done
fi
# A token lives ~1 h; get a fresh one so a slow cluster delete doesn't outlive it.
export GOOGLE_OAUTH_ACCESS_TOKEN=$(gcloud auth print-access-token)
# We make no load balancers (no Ingress, no LoadBalancer Services), so nothing
# outside Terraform blocks deleting the network.
$TF destroy -input=false -auto-approve

# CI's image job runs only while these repo variables exist.
if [[ -n "${GITHUB_REPO:-}" ]] && command -v gh >/dev/null; then
  for v in GCP_WIF_PROVIDER GCP_CI_SA GCP_REGISTRY; do
    GH_TOKEN=$(gh auth token -u "${GITHUB_REPO%%/*}") gh variable delete "$v" -R "$GITHUB_REPO" 2>/dev/null || true
  done
fi
rm -f "$GKE_KUBECONFIG"
echo "Destroyed. Leftover: project $GCP_PROJECT_ID + its state bucket (scripts/gcp-delete-project.sh)."
