# GitHub Actions pushes images without any stored key: GitHub's OIDC token is
# exchanged for short-lived Google credentials (Workload Identity Federation).
# Only workflows of one repo may do this.

resource "google_iam_workload_identity_pool" "github" {
  # Prefixed: a project may already have its own "github" pool (this one did).
  workload_identity_pool_id = "reelfarm-github"
  display_name              = "ReelFarm GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "reelfarm-github"
  display_name                       = "ReelFarm GitHub OIDC"
  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }
  # Refuse tokens from any other repository.
  attribute_condition = "assertion.repository == '${var.github_repo}'"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account" "ci" {
  account_id   = "reelfarm-ci"
  display_name = "ReelFarm CI (GitHub Actions)"
}

resource "google_service_account_iam_member" "ci_from_github" {
  service_account_id = google_service_account.ci.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repo}"
}

# Push to this one repository only.
resource "google_artifact_registry_repository_iam_member" "ci_push" {
  repository = google_artifact_registry_repository.images.name
  location   = google_artifact_registry_repository.images.location
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.ci.email}"
}
