variable "project_id" {
  description = "GCP project made by scripts/gcp-bootstrap.sh"
  type        = string
}

variable "billing_account" {
  description = "Billing account ID, for the budget alert"
  type        = string
}

variable "region" {
  description = "Mumbai: matches the cost model (api/reelfarm_api/costmodel.toml)"
  type        = string
  default     = "asia-south1"
}

variable "zone" {
  description = "One zone: GKE's free tier covers one zonal cluster's management fee"
  type        = string
  default     = "asia-south1-a"
}

variable "machine_type" {
  description = "Same machine type as the kind node labels and the cost model"
  type        = string
  default     = "e2-standard-4"
}

variable "spot_max_nodes" {
  description = "Upper bound for the spot render pool (min is 0)"
  type        = number
  default     = 3
}

variable "admin_cidrs" {
  description = "Who may reach the cluster's control plane (your IP as x.x.x.x/32)"
  type        = list(string)
}

variable "github_repo" {
  description = "owner/name of the repo whose Actions may push images"
  type        = string
}

variable "budget_amount" {
  description = "Monthly budget in the billing account's currency; email alerts at 50%, 90% and 100%"
  type        = number
  default     = 10
}

variable "budget_currency" {
  description = "Must match the billing account's currency (the budget API rejects others)"
  type        = string
  default     = "USD"
}
