from datetime import datetime, timedelta

import pytest

from reelfarm_api.cost_report import build
from reelfarm_api.costing import dead_attempts, price
from reelfarm_api.models import Attempt

T = datetime(2026, 12, 14, 12, 0, 0)


def done(frame, attempt=1, counted=True, pool="spot", wall=10.0, start=T):
    a = Attempt(frame=frame, attempt=attempt, status="done", counted=counted, pool=pool,
                instance_type="e2-standard-4", region="asia-south1", cpu_request=2.0,
                memory_request_gb=1.0, wall_seconds=wall, cpu_seconds=wall * 2, started_at=start)
    p = price(a.usage(wall, wall * 2))
    a.cost_usd, a.on_demand_usd, a.energy_wh, a.co2_g = (
        p["cost_usd"], p["on_demand_usd"], p["energy_wh"], p["co2_g"])
    return a


def killed(frame, attempt=1, start=T):
    return Attempt(frame=frame, attempt=attempt, status="started", counted=False, pool="spot",
                   instance_type="e2-standard-4", region="asia-south1", cpu_request=2.0,
                   memory_request_gb=1.0, started_at=start)


def test_clean_job():
    r = build([done(1), done(2)])
    assert r["frames_done"] == 2
    assert r["wasted_usd"] == 0
    assert r["total_usd"] == pytest.approx(r["kept_usd"])
    assert 0 < r["total_usd"] < r["on_demand_usd"]
    assert r["spot_savings_pct"] > 30
    assert r["co2_g_in_clean_region"] < r["co2_g"]


def test_killed_worker_is_estimated_as_waste():
    # attempt 1 killed; attempt 2 started 35 s later -> ~5 s of wasted work
    rows = [killed(1), done(1, attempt=2, start=T + timedelta(seconds=35))]
    r = build(rows)
    assert r["estimated_attempts"] == 1
    assert r["wasted_usd"] == pytest.approx(r["kept_usd"] * 5 / 10, rel=1e-3)
    assert r["frames"][0]["attempts"] == 2


def test_frame_still_rendering_is_not_priced():
    r = build([killed(1)])
    assert r["frames_done"] == 0 and r["total_usd"] == 0 and r["estimated_attempts"] == 0


def test_dead_attempts_shared_by_report_and_live_metrics():
    rows = [killed(1), killed(1, attempt=2, start=T + timedelta(seconds=40)),
            done(1, attempt=3, start=T + timedelta(seconds=80))]
    dead = dead_attempts(rows, kept_wall=10.0)
    assert [(a.attempt, s) for a, s, _ in dead] == [(1, 10.0), (2, 10.0)]  # capped by the render
    assert sum(p["cost_usd"] for *_, p in dead) == pytest.approx(build(rows)["wasted_usd"], rel=1e-3)
    # the last attempt still rendering is not dead yet
    assert dead_attempts([killed(1)], kept_wall=10.0) == []
