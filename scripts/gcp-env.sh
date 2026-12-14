# Sourced by the GKE scripts. Isolates ReelFarm's cloud work from anything else
# on this machine:
#   - its own gcloud configuration ("reelfarm"), never the default one;
#   - its own kubeconfig file, so the kind context is never touched.
# Settings come from .env (gitignored): GCP_ACCOUNT, GCP_BILLING_ACCOUNT,
# GCP_PROJECT_ID, GITHUB_REPO.
set -a; source .env; set +a
: "${GCP_ACCOUNT:?set GCP_ACCOUNT in .env}"
export CLOUDSDK_ACTIVE_CONFIG_NAME=reelfarm
export GKE_KUBECONFIG="$HOME/.kube/reelfarm-gke"
REGION=asia-south1
ZONE=asia-south1-a
