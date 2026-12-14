# Cost and carbon methodology

How ReelFarm turns "this frame ran on that node for N seconds" into dollars and
grams of CO2e. The code is `api/reelfarm_api/costing.py`, the numbers are in
`api/reelfarm_api/costmodel.toml`, and the tests in `api/tests/test_costing.py`
check each formula by hand.

These are **estimates**. They are meant to compare choices (spot vs on-demand,
Mumbai vs Finland, fewer retries), not to match a cloud bill to the cent.

## 1. What we measure

For every attempt (one delivery of one frame to a worker), the worker reports:

| Field | Where it comes from |
|---|---|
| `wall_seconds` | Render + upload time, measured by the worker |
| `cpu_seconds` | CPU time used by Blender (from the OS) |
| `cpu_request`, `memory_request_gb` | The pod's resource requests (downward API) |
| `pool` | Node label `cloud.google.com/gke-spot` (`true` → spot) |
| `instance_type` | Node label `node.kubernetes.io/instance-type` |
| `region` | Node label `topology.kubernetes.io/region` |

The node labels are the ones GKE sets itself. On kind we copy them
(`infra/kind/cluster.yaml`, `scripts/cluster-up.sh`), so the code is the same
on both. The worker reads its node's labels once at start-up (RBAC: `get nodes`).

## 2. Cost

**Rule: a frame pays for what its pod reserved, for as long as it ran.**
This is how GKE cost allocation and OpenCost split a node's cost. CPU that is
reserved but idle is still paid for, so we do not hide it.

GCP prices E2 machines as a vCPU part plus a memory part. We split the node
price the same way:

```
per_vCPU_hour = node_price_per_hour × cpu_share / vcpus
per_GB_hour   = node_price_per_hour × (1 − cpu_share) / memory_gb

cost = (cpu_request × per_vCPU_hour + memory_request_gb × per_GB_hour) × wall_hours
```

`node_price_per_hour` is the spot price on spot nodes and the on-demand price
otherwise. We also compute the **on-demand what-if** (same formula, on-demand
price) for every attempt. **Spot savings** = on-demand what-if − actual cost.

Check: a pod that reserves the whole node (4 vCPU, 16 GB) for one hour costs
exactly the node's hourly price.

| Number | Value | Source |
|---|---|---|
| Machine type | e2-standard-4 (4 vCPU, 16 GB) | Same label on kind and GKE |
| On-demand | $0.161 / hour | GCP list price, asia-south1, via devzero.io listing, 2026-12-14 |
| Spot | $0.097 / hour | Same. Spot prices can change up to once a month |
| `cpu_share` | 0.651 | E2 unit prices: 4 × $0.021811 vCPU + 16 × $0.002923 GB (us-central1) |

Not included: discounts (sustained use, committed use), tax, disks, network,
the control plane, and the on-demand node that runs Postgres, NATS and storage.
This is **render cost only**.

## 3. Energy

We use the [Cloud Carbon Footprint](https://www.cloudcarbonfootprint.org/docs/methodology/)
(CCF) power model for GCP:

```
utilization = cpu_seconds / (wall_seconds × cpu_request)        (clamped to 0..1)
cpu_watts   = cpu_request × (min_W + utilization × (max_W − min_W))
mem_watts   = memory_request_gb × W_per_GB
energy_Wh   = (cpu_watts + mem_watts) × wall_hours × PUE
```

| Number | Value | Source |
|---|---|---|
| `min_W` per vCPU | 0.71 W | CCF, GCP median (idle) |
| `max_W` per vCPU | 4.26 W | CCF, GCP median (100% busy) |
| `W_per_GB` | 0.392 W | CCF memory coefficient |
| PUE | 1.10 | Google data-centre average (cooling and power losses) |
| Default utilization | 50% | CCF fallback, used when we did not measure CPU (failed or killed attempts) |

Spot and on-demand nodes are the same hardware, so **spot changes cost, not
carbon**.

## 4. Carbon

```
co2_g = energy_Wh / 1000 × grid_g_per_kWh
```

| Region | Grid intensity | Source |
|---|---|---|
| asia-south1 (Mumbai), where we pretend to run | 679 gCO2e/kWh | [Google Cloud region carbon data](https://cloud.google.com/sustainability/region-carbon) |
| europe-north1 (Finland), the what-if | 39 gCO2e/kWh | Same |

This is **location-based** (the average grid), not market-based (it ignores
the clean energy Google buys). Google's own Carbon Footprint report also uses
other methods, so its numbers will differ.

The **clean-region what-if** is the same energy on Finland's grid. It shows how
much region choice matters. Moving the work is not built yet: carbon-aware
scheduling is a stretch goal.

Not included: embodied carbon (making the servers), network, storage, and idle
nodes.

## 5. Retries and killed workers

Every attempt is priced, not only the one we kept:

| Attempt | How it is priced | Shown as |
|---|---|---|
| The `done` we kept | Measured wall and CPU time | `kept_usd` |
| A second `done` for the same frame | Measured | `wasted_usd` |
| `failed` | finished − started; CPU at 50% | `wasted_usd` |
| Killed mid-render (no report) | **Estimated**: (next attempt start − this start − 30 s ack_wait), capped at one full render of that frame; CPU at 50% | `wasted_usd`, counted in `estimated_attempts` |

A killed worker sends nothing, so its cost appears only in
`GET /jobs/{id}/cost` (computed when asked), not in the Prometheus counters.

## 6. Where to see it

- `make cost` (or `make cost JOB=<id>`): a per-frame table and totals.
- `GET /jobs/{id}/cost`: the same as JSON.
- Grafana "ReelFarm" dashboard: cost, spot savings, wasted cost and CO2e (24 h),
  plus cost per hour by pool.
- Prometheus counters `reelfarm_cost_usd_total{pool,result}`,
  `reelfarm_on_demand_cost_usd_total{pool}`, `reelfarm_energy_wh_total{pool}` and
  `reelfarm_co2_grams_total{pool}`. There are no job IDs in labels; per-job detail lives in Postgres.

## 7. Updating the numbers

Edit `costmodel.toml`, change `as_of`, and update the tables above. Old attempts
keep the cost they were given when they finished. Only new attempts use the new
numbers.
