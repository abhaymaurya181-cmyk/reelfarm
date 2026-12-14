output "cluster_name" {
  value = google_container_cluster.this.name
}

output "cluster_zone" {
  value = google_container_cluster.this.location
}

output "registry" {
  description = "Docker registry prefix for images"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.images.repository_id}"
}

output "scenes_bucket" {
  value = google_storage_bucket.scenes.name
}

output "frames_bucket" {
  value = google_storage_bucket.frames.name
}

output "wif_provider" {
  description = "For google-github-actions/auth (workload_identity_provider)"
  value       = google_iam_workload_identity_pool_provider.github.name
}

output "ci_service_account" {
  value = google_service_account.ci.email
}
