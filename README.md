# ReelFarm

A cloud-native render farm on Kubernetes with per-frame cost and carbon tracking.

**Status:** Phase 7 (web UI: submit jobs, live frame grid, cost and carbon) done; Phase 8 (GKE with Terraform) next. See [docs/plan.md](docs/plan.md) and [docs/progress.md](docs/progress.md).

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
