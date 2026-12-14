# ReelFarm

A cloud-native render farm on Kubernetes with per-frame cost and carbon tracking.

**Status:** Phase 8 (GKE with Terraform and keyless CI) done; Phase 9 (polish) next. See [docs/plan.md](docs/plan.md) and [docs/progress.md](docs/progress.md).

## Run locally

Needs Docker, kind and kubectl.

```bash
make up            # cluster, storage, monitoring, NATS, Postgres, KEDA
make render-one    # renders one frame and creates the demo scene
make deploy        # API + workers
make watch         # (other terminal) queue and worker count
make submit-job    # 20-frame job: workers go 0 -> 4 -> 0
make chaos         # kill pods, nodes and the API mid-job; every frame must still be right
make grafana       # dashboard on http://localhost:3000 (password in .env)
make cost          # what the newest job cost, spot savings and its CO2
make ui            # web UI on http://localhost:3001: submit a job, watch frames render
```

## Run on GKE

Needs gcloud, Terraform and a GCP billing account. Set `GCP_ACCOUNT`,
`GCP_BILLING_ACCOUNT` and `GITHUB_REPO` in `.env` (see `.env.example`).

```bash
make gke-bootstrap # gcloud config, project, Terraform state bucket
make gke-up        # Terraform, platform, CI-built images, demo scene
make gke-submit    # 12-frame job: spot nodes go 0 -> 3 -> 0
make gke-ui        # web UI on http://localhost:3001
make gke-down      # destroy everything Terraform made
```

Images are built by GitHub Actions and pushed to Artifact Registry using
Workload Identity Federation: there are no keys in GitHub. See
[ADR 0010](docs/decisions/0010-gke.md).
