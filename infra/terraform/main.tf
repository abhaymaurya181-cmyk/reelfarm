# ReelFarm on GKE. Everything here goes away with `terraform destroy`
# (or deleting the project). See docs/decisions/0010-gke.md.

data "google_project" "this" {}

locals {
  apis = [
    "container.googleapis.com",
    "artifactregistry.googleapis.com",
    "storage.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "sts.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
  ]
  # Workload Identity: a Kubernetes ServiceAccount is a Google principal by itself
  # (no Google service account, no key, no annotation).
  wi_pool = "${var.project_id}.svc.id.goog"
  ksa = {
    worker = "principal://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/${local.wi_pool}/subject/ns/reelfarm/sa/worker"
    api    = "principal://iam.googleapis.com/projects/${data.google_project.this.number}/locations/global/workloadIdentityPools/${local.wi_pool}/subject/ns/reelfarm/sa/api"
  }
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

# ---------- Network ----------

resource "google_compute_network" "vpc" {
  name                    = "reelfarm"
  auto_create_subnetworks = false
  depends_on              = [google_project_service.apis]
}

resource "google_compute_subnetwork" "nodes" {
  name                     = "reelfarm-nodes"
  network                  = google_compute_network.vpc.id
  region                   = var.region
  ip_cidr_range            = "10.10.0.0/20"
  private_ip_google_access = true
  secondary_ip_range {
    range_name    = "pods"
    ip_cidr_range = "10.20.0.0/16"
  }
  secondary_ip_range {
    range_name    = "services"
    ip_cidr_range = "10.30.0.0/20"
  }
}

# ---------- GKE ----------

# Nodes run as a small service account, not the default Compute one (Editor).
resource "google_service_account" "nodes" {
  account_id   = "reelfarm-nodes"
  display_name = "ReelFarm GKE nodes"
}

resource "google_project_iam_member" "nodes" {
  for_each = toset([
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/monitoring.viewer",
    "roles/stackdriver.resourceMetadata.writer",
    "roles/artifactregistry.reader",
  ])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.nodes.email}"
}

resource "google_container_cluster" "this" {
  name     = "reelfarm"
  location = var.zone

  network         = google_compute_network.vpc.id
  subnetwork      = google_compute_subnetwork.nodes.id
  networking_mode = "VPC_NATIVE"
  ip_allocation_policy {
    cluster_secondary_range_name  = "pods"
    services_secondary_range_name = "services"
  }

  # No default node pool: we manage both pools below.
  initial_node_count = 0

  release_channel {
    channel = "REGULAR"
  }
  workload_identity_config {
    workload_pool = local.wi_pool
  }
  master_authorized_networks_config {
    dynamic "cidr_blocks" {
      for_each = var.admin_cidrs
      content {
        cidr_block   = cidr_blocks.value
        display_name = "admin"
      }
    }
  }
  # We run our own Prometheus; keep Google's logging/monitoring to system parts (cheaper).
  logging_config {
    enable_components = ["SYSTEM_COMPONENTS"]
  }
  monitoring_config {
    enable_components = ["SYSTEM_COMPONENTS"]
    managed_prometheus {
      enabled = false
    }
  }
  cost_management_config {
    enabled = true # GKE cost allocation: compare with our own per-frame numbers
  }

  deletion_protection = false # demo cluster: `terraform destroy` must work
  depends_on          = [google_project_service.apis]
}

# Postgres, NATS, monitoring, API and UI. Never spot.
resource "google_container_node_pool" "on_demand" {
  name       = "on-demand"
  cluster    = google_container_cluster.this.id
  location   = var.zone
  node_count = 1

  node_config {
    machine_type    = var.machine_type
    disk_type       = "pd-balanced"
    disk_size_gb    = 50
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    labels          = { "reelfarm.io/pool" = "on-demand" }
    workload_metadata_config {
      mode = "GKE_METADATA" # pods get Workload Identity, not the node's identity
    }
    shielded_instance_config {
      enable_secure_boot = true
    }
  }
  management {
    auto_repair  = true
    auto_upgrade = true
  }
}

# Render workers only. Scales to zero when the queue is empty (KEDA -> pods,
# cluster autoscaler -> nodes). GKE adds the cloud.google.com/gke-spot label.
resource "google_container_node_pool" "spot" {
  name     = "spot"
  cluster  = google_container_cluster.this.id
  location = var.zone

  autoscaling {
    min_node_count  = 0
    max_node_count  = var.spot_max_nodes
    location_policy = "ANY" # take spot capacity wherever it is free
  }

  node_config {
    machine_type    = var.machine_type
    spot            = true
    disk_type       = "pd-balanced"
    disk_size_gb    = 50
    service_account = google_service_account.nodes.email
    oauth_scopes    = ["https://www.googleapis.com/auth/cloud-platform"]
    labels          = { "reelfarm.io/pool" = "spot" }
    # Same taint as kind: only pods that tolerate spot land here.
    taint {
      key    = "cloud.google.com/gke-spot"
      value  = "true"
      effect = "NO_SCHEDULE"
    }
    workload_metadata_config {
      mode = "GKE_METADATA"
    }
    shielded_instance_config {
      enable_secure_boot = true
    }
  }
  management {
    auto_repair  = true
    auto_upgrade = true
  }
}

# ---------- Images ----------

resource "google_artifact_registry_repository" "images" {
  repository_id = "reelfarm"
  location      = var.region
  format        = "DOCKER"
  description   = "ReelFarm images, pushed by GitHub Actions"
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 5
    }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      older_than = "604800s" # 7 days
    }
  }
  depends_on = [google_project_service.apis]
}

# ---------- Storage ----------

resource "google_storage_bucket" "scenes" {
  name                        = "${var.project_id}-scenes"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
}

resource "google_storage_bucket" "frames" {
  name                        = "${var.project_id}-frames"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true
  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 30
    }
  }
}

# Workers read scenes and write frames (and the scene job writes scenes).
resource "google_storage_bucket_iam_member" "worker" {
  for_each = {
    scenes = google_storage_bucket.scenes.name
    frames = google_storage_bucket.frames.name
  }
  bucket = each.value
  role   = "roles/storage.objectUser"
  member = local.ksa.worker
  # The "<project>.svc.id.goog" identity pool exists only once the cluster does.
  depends_on = [google_container_cluster.this]
}

# The API only reads: scene list and frame PNGs for the UI.
resource "google_storage_bucket_iam_member" "api" {
  for_each = {
    scenes = google_storage_bucket.scenes.name
    frames = google_storage_bucket.frames.name
  }
  bucket = each.value
  role   = "roles/storage.objectViewer"
  member = local.ksa.api
  # The "<project>.svc.id.goog" identity pool exists only once the cluster does.
  depends_on = [google_container_cluster.this]
}

# ---------- Cost guardrail ----------

resource "google_billing_budget" "reelfarm" {
  billing_account = var.billing_account
  display_name    = "ReelFarm demo"
  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
  }
  amount {
    specified_amount {
      currency_code = var.budget_currency
      units         = tostring(var.budget_amount)
    }
  }
  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }
  depends_on = [google_project_service.apis]
}
