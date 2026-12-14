"""Cost and carbon for one job, from its attempt rows (GET /jobs/{id}/cost).

Finished attempts were priced when their event arrived (events.py). Attempts
whose worker was killed mid-render never report back; here we estimate how
long they ran (costing.dead_attempt_seconds) and price them as wasted work.
"""

from collections import defaultdict

from .costing import dead_attempt_seconds, model, price


def build(attempts: list) -> dict:
    """`attempts`: Attempt rows of one job, any order."""
    m = model()
    grid = m["grid_g_per_kwh"]
    by_frame = defaultdict(list)
    for a in attempts:
        by_frame[a.frame].append(a)

    frames, totals = [], defaultdict(float)
    by_pool = defaultdict(lambda: defaultdict(float))
    estimated = 0
    for frame, rows in sorted(by_frame.items()):
        rows.sort(key=lambda a: a.attempt)
        kept = next((a for a in rows if a.counted), None)
        f = {"frame": frame, "attempts": len(rows), "node": kept.node if kept else None,
             "pool": kept.pool if kept else None, "cost_usd": 0.0, "wasted_usd": 0.0,
             "energy_wh": 0.0, "co2_g": 0.0}
        for i, a in enumerate(rows):
            if a.cost_usd is not None:
                p = {"cost_usd": a.cost_usd, "on_demand_usd": a.on_demand_usd,
                     "energy_wh": a.energy_wh, "co2_g": a.co2_g}
            elif a.status == "started":  # never reported back: estimate
                nxt = rows[i + 1].started_at if i + 1 < len(rows) else None
                secs = dead_attempt_seconds(a.started_at, nxt, kept.wall_seconds if kept else None)
                if secs is None:
                    continue  # still rendering, or nothing to compare with
                p = price(a.usage(secs, None))
                estimated += 1
            else:
                continue
            key = "cost_usd" if a.counted else "wasted_usd"
            f[key] += p["cost_usd"]
            f["energy_wh"] += p["energy_wh"]
            f["co2_g"] += p["co2_g"]
            totals[key] += p["cost_usd"]
            totals["on_demand_usd"] += p["on_demand_usd"]
            totals["energy_wh"] += p["energy_wh"]
            totals["co2_g"] += p["co2_g"]
            pool = by_pool[a.pool or "unknown"]
            pool["cost_usd"] += p["cost_usd"]
            pool["attempts"] += 1
        frames.append({k: round(v, 6) if isinstance(v, float) else v for k, v in f.items()})

    done = sum(1 for rows in by_frame.values() if any(a.counted for a in rows))
    total_usd = totals["cost_usd"] + totals["wasted_usd"]
    savings = totals["on_demand_usd"] - total_usd
    clean = totals["energy_wh"] / 1000 * grid[m["model"]["clean_region"]]
    r6 = lambda x: round(x, 6)  # noqa: E731
    return {
        "frames_done": done,
        "total_usd": r6(total_usd),
        "kept_usd": r6(totals["cost_usd"]),
        "wasted_usd": r6(totals["wasted_usd"]),
        "on_demand_usd": r6(totals["on_demand_usd"]),
        "spot_savings_usd": r6(savings),
        "spot_savings_pct": round(100 * savings / totals["on_demand_usd"], 1) if totals["on_demand_usd"] else 0.0,
        "usd_per_frame": r6(total_usd / done) if done else None,
        "energy_wh": r6(totals["energy_wh"]),
        "co2_g": r6(totals["co2_g"]),
        "co2_g_per_frame": r6(totals["co2_g"] / done) if done else None,
        "co2_g_in_clean_region": r6(clean),
        "estimated_attempts": estimated,  # killed workers whose run time we estimated
        "by_pool": {k: {"attempts": int(v["attempts"]), "cost_usd": r6(v["cost_usd"])} for k, v in by_pool.items()},
        "model": {
            "as_of": m["model"]["as_of"],
            "region": m["model"]["region"],
            "clean_region": m["model"]["clean_region"],
            "grid_g_per_kwh": grid,
            "methodology": "docs/METHODOLOGY.md",
        },
        "frames": frames,
    }
