terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }
  # State lives in a GCS bucket made by scripts/gcp-bootstrap.sh (versioned).
  # `terraform init -backend-config="bucket=<project>-tfstate"`
  backend "gcs" {
    prefix = "reelfarm"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  # Quota and billing for API calls go to this project, not to the caller's
  # default one (needed for the budget API with user credentials).
  user_project_override = true
  billing_project       = var.project_id
}
