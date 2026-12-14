#!/usr/bin/env bash
# Write a kubeconfig for the GKE cluster into its own file ($GKE_KUBECONFIG).
#
# GKE accepts a Google OAuth access token as the Kubernetes bearer token. The
# usual helper is gke-gcloud-auth-plugin; here kubectl's "exec" credential hook
# asks gcloud (with the reelfarm configuration) for a fresh token instead, so no
# extra package is needed. Tokens live 1 hour; kubectl asks again when needed.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gcp-env.sh
NAME=$(terraform -chdir=infra/terraform output -raw cluster_name)
LOC=$(terraform -chdir=infra/terraform output -raw cluster_zone)
read -r ENDPOINT CA < <(gcloud container clusters describe "$NAME" --location "$LOC" \
  --format='value(endpoint,masterAuth.clusterCaCertificate)')

mkdir -p "$(dirname "$GKE_KUBECONFIG")"
cat > "$GKE_KUBECONFIG" <<EOF
apiVersion: v1
kind: Config
clusters:
  - name: reelfarm-gke
    cluster:
      server: https://$ENDPOINT
      certificate-authority-data: $CA
users:
  - name: reelfarm-gke
    user:
      exec:
        apiVersion: client.authentication.k8s.io/v1beta1
        command: bash
        args:
          - -c
          - >-
            CLOUDSDK_ACTIVE_CONFIG_NAME=reelfarm gcloud auth print-access-token
            | python3 -c 'import sys,json; print(json.dumps({"apiVersion":"client.authentication.k8s.io/v1beta1","kind":"ExecCredential","status":{"token":sys.stdin.read().strip()}}))'
        interactiveMode: Never
contexts:
  - name: reelfarm-gke
    context: { cluster: reelfarm-gke, user: reelfarm-gke }
current-context: reelfarm-gke
EOF
chmod 600 "$GKE_KUBECONFIG"
echo "Wrote $GKE_KUBECONFIG (use: KUBECONFIG=$GKE_KUBECONFIG kubectl ...)"
