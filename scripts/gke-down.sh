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
# Helm-made load balancers/disks would block network deletion; we make none
# (no Ingress, no LoadBalancer Services). PVC disks go with the cluster.
$TF destroy -input=false -auto-approve

# CI's image job runs only while these repo variables exist.
if [[ -n "${GITHUB_REPO:-}" ]] && command -v gh >/dev/null; then
  for v in GCP_WIF_PROVIDER GCP_CI_SA GCP_REGISTRY; do
    GH_TOKEN=$(gh auth token -u "${GITHUB_REPO%%/*}") gh variable delete "$v" -R "$GITHUB_REPO" 2>/dev/null || true
  done
fi
rm -f "$GKE_KUBECONFIG"
echo "Destroyed. Leftover: project $GCP_PROJECT_ID + its state bucket (scripts/gcp-delete-project.sh)."
