# ReelFarm

A cloud-native render farm on Kubernetes with per-frame cost and carbon tracking.

**Status:** Phase 5b (OpenTelemetry traces in Tempo, one trace per job) done; Phase 6 (cost and carbon per frame) next. See [docs/plan.md](docs/plan.md) and [docs/progress.md](docs/progress.md).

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
```
