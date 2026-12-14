"""Turn what one attempt used into dollars, energy and CO2.

Pure functions, no database: easy to test, and the formulas match
docs/METHODOLOGY.md line by line. Numbers come from costmodel.toml.

A frame pays for what its pod *reserved* (CPU and memory requests) for as long
as it ran, the same rule GKE cost allocation and OpenCost use. Reserved but
idle CPU is still paid for, so it is not hidden.
"""

import tomllib
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from pathlib import Path

MODEL_PATH = Path(__file__).with_name("costmodel.toml")
ACK_WAIT = 30.0  # seconds; must match the FRAMES consumer (queue.py)


@cache
def model() -> dict:
    return tomllib.loads(MODEL_PATH.read_text())


@dataclass
class Usage:
    pool: str | None             # "spot" | "on-demand" | None (unknown: priced as on-demand)
    instance_type: str | None
    region: str | None
    cpu_request: float | None    # vCPUs reserved by the pod
    memory_request_gb: float | None
    wall_seconds: float
    cpu_seconds: float | None    # measured CPU time; None = not measured


def price(u: Usage) -> dict:
    m = model()
    itype = u.instance_type if u.instance_type in m["prices"] else m["model"]["default_instance_type"]
    p = m["prices"][itype]
    cpu = u.cpu_request or p["vcpus"]            # no request known: assume the whole node
    mem = u.memory_request_gb or p["memory_gb"]
    hours = max(u.wall_seconds, 0.0) / 3600

    def cost(node_per_hour: float) -> float:
        per_vcpu_hour = node_per_hour * p["cpu_share"] / p["vcpus"]
        per_gb_hour = node_per_hour * (1 - p["cpu_share"]) / p["memory_gb"]
        return (cpu * per_vcpu_hour + mem * per_gb_hour) * hours

    on_demand = cost(p["on_demand_usd_per_hour"])
    actual = cost(p["spot_usd_per_hour"]) if u.pool == "spot" else on_demand

    pw = m["power"]
    if u.cpu_seconds is not None and u.wall_seconds > 0:
        util = min(max(u.cpu_seconds / (u.wall_seconds * cpu), 0.0), 1.0)
    else:
        util = pw["default_utilization"]
    watts = cpu * (pw["min_watts_per_vcpu"] + util * (pw["max_watts_per_vcpu"] - pw["min_watts_per_vcpu"]))
    watts += mem * pw["watts_per_gb_memory"]
    energy_wh = watts * hours * pw["pue"]

    grid = m["grid_g_per_kwh"]
    region = u.region if u.region in grid else m["model"]["region"]
    return {
        "cost_usd": actual,
        "on_demand_usd": on_demand,
        "energy_wh": energy_wh,
        "co2_g": energy_wh / 1000 * grid[region],
        "co2_g_clean_region": energy_wh / 1000 * grid[m["model"]["clean_region"]],
        "utilization": util,
    }


def dead_attempt_seconds(started: datetime | None, next_started: datetime | None,
                         kept_wall: float | None) -> float | None:
    """A worker killed mid-render reports nothing. Estimate how long it ran.

    The next attempt starts about ACK_WAIT after the last heartbeat, so the dead
    one ran roughly (gap - ACK_WAIT), and never longer than a full render.
    Same estimate as scripts/chaos_check.py. None if we cannot tell.
    """
    if not (started and next_started and kept_wall):
        return None
    gap = (next_started - started).total_seconds()
    return min(max(0.0, gap - ACK_WAIT), kept_wall)


def dead_attempts(rows: list, kept_wall: float | None) -> list[tuple]:
    """Attempts of one frame (sorted by attempt number) whose worker died.

    An attempt that never reported back but has a later attempt after it is
    dead. Returns (attempt, estimated seconds, price) for each one. Used by the
    cost report and, live, by the event recorder when the frame finishes, so
    Grafana and GET /jobs/{id}/cost agree.
    """
    out = []
    for i, a in enumerate(rows):
        if a.cost_usd is not None or a.status != "started" or i + 1 >= len(rows):
            continue
        secs = dead_attempt_seconds(a.started_at, rows[i + 1].started_at, kept_wall)
        if secs is not None:
            out.append((a, secs, price(a.usage(secs, None))))
    return out

