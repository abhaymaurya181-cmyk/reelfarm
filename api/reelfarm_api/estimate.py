"""How long will a job take, and what will it cost? (ML-3, ADR 0011)

The predictor (ml/reelfarm_ml/serve.py) gives seconds per frame from the
@champion model. This module asks it and turns that into a plan:
  workers  = min(frames, max workers)      KEDA scales to that, all of them busy
  compute  = sum of frame seconds           what we pay for
  wall     = startup + compute / workers    when the last frame should land
  cost     = compute priced like a real attempt, all-spot vs all-on-demand
An estimate must never block a job: any failure here means "no estimate".
"""

import logging

import httpx

from . import costing
from .config import settings

log = logging.getLogger(__name__)


async def predict(client: httpx.AsyncClient, features: dict, samples: int, resolution_pct: int,
                  frame_start: int, frame_end: int) -> dict:
    """Seconds per frame from the predictor. Raises on any failure."""
    workers = expected_workers(frame_end - frame_start + 1)
    r = await client.post(f"{settings.predictor_url}/predict", timeout=settings.predictor_timeout, json={
        "scene": features, "samples": samples, "resolution_pct": resolution_pct,
        "frame_start": frame_start, "frame_end": frame_end, "sharing_workers": workers,
    })
    r.raise_for_status()
    return r.json()


def expected_workers(frames: int) -> int:
    return max(1, min(frames, settings.max_workers))


def plan(seconds: list[float]) -> dict:
    """Pure: per-frame seconds -> wall time and cost."""
    workers = expected_workers(len(seconds))
    compute = sum(seconds)

    def price(pool: str) -> float:
        return costing.price(costing.Usage(
            pool=pool, instance_type=None, region=None, cpu_request=settings.worker_cpu_request,
            memory_request_gb=settings.worker_memory_gb, wall_seconds=compute, cpu_seconds=None,
        ))["cost_usd"]

    return {
        "frames": len(seconds),
        "workers": workers,
        "seconds_per_frame": compute / len(seconds),
        "compute_seconds": compute,
        "wall_seconds": settings.startup_seconds + compute / workers,
        "spot_usd": price("spot"),
        "on_demand_usd": price("on-demand"),
    }
