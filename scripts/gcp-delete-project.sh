#!/usr/bin/env bash
# Last step of cleanup: delete the whole ReelFarm GCP project (and with it the
# Terraform state bucket and anything else left). Google keeps a deleted
# project restorable for 30 days, then removes it for good.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gcp-env.sh
: "${GCP_PROJECT_ID:?GCP_PROJECT_ID not set}"
[[ "$GCP_PROJECT_ID" == reelfarm-* ]] || { echo "Refusing: $GCP_PROJECT_ID is not a reelfarm-* project"; exit 1; }

gcloud projects delete "$GCP_PROJECT_ID" --quiet
sed -i '/^GCP_PROJECT_ID=/d' .env
rm -f infra/terraform/terraform.tfvars "$GKE_KUBECONFIG"
CLOUDSDK_ACTIVE_CONFIG_NAME=default gcloud config configurations delete reelfarm --quiet 2>/dev/null || true
echo "Deleted project $GCP_PROJECT_ID (restorable for 30 days with: gcloud projects undelete $GCP_PROJECT_ID)."
