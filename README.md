# ReelFarm

A cloud-native render farm on Kubernetes with per-frame cost and carbon tracking.

**Status:** Phase 2 (job API + queue + 3 workers) done; Phase 3 (scale to zero with KEDA) next. See [docs/plan.md](docs/plan.md) and [docs/progress.md](docs/progress.md).

## Run locally

Needs Docker, kind and kubectl.

```bash
make up            # cluster, storage, NATS, Postgres
make render-one    # renders one frame and creates the demo scene
make deploy        # API + workers
make submit-job    # 20-frame job
```
