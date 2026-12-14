#!/usr/bin/env bash
# One-time: a new GCP project for ReelFarm, linked to billing, plus the bucket
# that holds Terraform's state. Everything else is Terraform (infra/terraform).
#   GCP_ACCOUNT=... GCP_BILLING_ACCOUNT=... GITHUB_REPO=owner/reelfarm in .env
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/gcp-env.sh
: "${GCP_BILLING_ACCOUNT:?set GCP_BILLING_ACCOUNT in .env}"
: "${GITHUB_REPO:?set GITHUB_REPO in .env}"

# A gcloud configuration of our own: the default one is left alone.
gcloud config configurations describe reelfarm >/dev/null 2>&1 \
  || gcloud config configurations create reelfarm --no-activate >/dev/null
gcloud config set account "$GCP_ACCOUNT" >/dev/null

# Project ID: generated once, kept in .env.
if [[ -z "${GCP_PROJECT_ID:-}" ]]; then
  GCP_PROJECT_ID="reelfarm-$(openssl rand -hex 3)"
  echo "GCP_PROJECT_ID=$GCP_PROJECT_ID" >> .env
fi
gcloud projects describe "$GCP_PROJECT_ID" >/dev/null 2>&1 \
  || gcloud projects create "$GCP_PROJECT_ID" --name="ReelFarm"
gcloud config set project "$GCP_PROJECT_ID" >/dev/null
gcloud billing projects link "$GCP_PROJECT_ID" --billing-account "$GCP_BILLING_ACCOUNT" >/dev/null
gcloud services enable storage.googleapis.com cloudresourcemanager.googleapis.com \
  serviceusage.googleapis.com cloudbilling.googleapis.com

STATE="gs://$GCP_PROJECT_ID-tfstate"
gcloud storage buckets describe "$STATE" >/dev/null 2>&1 \
  || gcloud storage buckets create "$STATE" --location="$REGION" \
       --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "$STATE" --versioning >/dev/null

# The budget must use the billing account's own currency. About $10 either way.
CURRENCY=$(gcloud billing accounts describe "$GCP_BILLING_ACCOUNT" --format='value(currencyCode)')
case "$CURRENCY" in INR) AMOUNT=850 ;; *) AMOUNT=10 ;; esac

cat > infra/terraform/terraform.tfvars <<EOF
# Written by scripts/gcp-bootstrap.sh (gitignored)
project_id      = "$GCP_PROJECT_ID"
billing_account = "$GCP_BILLING_ACCOUNT"
github_repo     = "$GITHUB_REPO"
admin_cidrs     = ["$(curl -fsS https://api.ipify.org)/32"]
budget_currency = "$CURRENCY"
budget_amount   = $AMOUNT
EOF
echo "Project $GCP_PROJECT_ID ready (billing linked, state bucket $STATE)."
