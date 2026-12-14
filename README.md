# ReelFarm

A cloud-native render farm on Kubernetes with per-frame cost and carbon tracking.

**Status:** Phase 3 (KEDA scales workers 0 → N → 0) done; Phase 4 (chaos: spot kills) next. See [docs/plan.md](docs/plan.md) and [docs/progress.md](docs/progress.md).

## Run locally

Needs Docker, kind and kubectl.

```bash
make up            # cluster, storage, NATS, Postgres, KEDA
make render-one    # renders one frame and creates the demo scene
make deploy        # API + workers
make watch         # (other terminal) queue and worker count
make submit-job    # 20-frame job: workers go 0 -> 4 -> 0
```
