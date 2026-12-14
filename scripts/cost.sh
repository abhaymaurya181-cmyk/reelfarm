#!/usr/bin/env bash
# Phase 6 demo: cost, spot savings and CO2 for one job (default: the newest).
#   ./scripts/cost.sh [job-id]
set -euo pipefail
NS=reelfarm; PORT=18001

kubectl -n "$NS" port-forward svc/api "$PORT:8000" >/dev/null 2>&1 &
PF=$!; trap 'kill $PF 2>/dev/null' EXIT
for _ in $(seq 1 20); do curl -sf "localhost:$PORT/healthz" >/dev/null && break; sleep 0.5; done

JOB=${1:-$(curl -sf "localhost:$PORT/jobs?limit=1" | python3 -c 'import sys,json; print(json.load(sys.stdin)[0]["id"])')}
COST=$(curl -sf "localhost:$PORT/jobs/$JOB/cost")
python3 - "$COST" <<'EOF'
import json, sys
c = json.loads(sys.argv[1]); m = c["model"]
usd = lambda x: f"${x:.5f}"
print(f"Job {c['job_id']}  ({c['frames_done']} frames done, prices as of {m['as_of']}, region {m['region']})")
print()
print(f"{'frame':>5} {'tries':>5} {'pool':>9} {'cost':>10} {'wasted':>10} {'CO2e g':>8}")
for f in c["frames"]:
    print(f"{f['frame']:>5} {f['attempts']:>5} {f['pool'] or '-':>9} {usd(f['cost_usd']):>10} "
          f"{usd(f['wasted_usd']):>10} {f['co2_g']:>8.3f}")
print()
print(f"Total cost       {usd(c['total_usd'])}  (kept {usd(c['kept_usd'])}, wasted {usd(c['wasted_usd'])})")
if c["usd_per_frame"] is not None:
    print(f"Per frame        {usd(c['usd_per_frame'])}  {c['co2_g_per_frame']:.3f} g CO2e")
print(f"All on-demand    {usd(c['on_demand_usd'])}  spot saved {usd(c['spot_savings_usd'])} ({c['spot_savings_pct']}%)")
print(f"Energy           {c['energy_wh']:.2f} Wh   CO2e {c['co2_g']:.2f} g")
g = m["grid_g_per_kwh"]
print(f"Same job in {m['clean_region']}: {c['co2_g_in_clean_region']:.2f} g CO2e "
      f"(grid {g[m['clean_region']]} vs {g[m['region']]} g/kWh)")
if c["estimated_attempts"]:
    print(f"Note: {c['estimated_attempts']} killed attempt(s) estimated (see docs/METHODOLOGY.md)")
EOF
