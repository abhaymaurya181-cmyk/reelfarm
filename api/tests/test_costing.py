from datetime import datetime, timedelta

import pytest

from reelfarm_api.costing import Usage, dead_attempt_seconds, model, price


def usage(**kw):
    base = dict(pool="spot", instance_type="e2-standard-4", region="asia-south1",
                cpu_request=2.0, memory_request_gb=1.0, wall_seconds=3600.0, cpu_seconds=7200.0)
    return Usage(**{**base, **kw})


def test_whole_node_for_an_hour_costs_the_node_price():
    p = model()["prices"]["e2-standard-4"]
    r = price(usage(pool="on-demand", cpu_request=4, memory_request_gb=16, cpu_seconds=None))
    assert r["cost_usd"] == pytest.approx(p["on_demand_usd_per_hour"])
    r = price(usage(pool="spot", cpu_request=4, memory_request_gb=16, cpu_seconds=None))
    assert r["cost_usd"] == pytest.approx(p["spot_usd_per_hour"])


def test_spot_is_cheaper_and_on_demand_is_the_what_if():
    spot, od = price(usage(pool="spot")), price(usage(pool="on-demand"))
    assert spot["cost_usd"] < spot["on_demand_usd"]
    assert od["cost_usd"] == od["on_demand_usd"] == spot["on_demand_usd"]


def test_unknown_pool_is_priced_as_on_demand():
    r = price(usage(pool=None))
    assert r["cost_usd"] == r["on_demand_usd"]


def test_energy_formula_by_hand():
    # 2 vCPU fully busy for 1 h + 1 GB: (2 * 4.26 + 0.392) W * 1 h * PUE 1.1
    r = price(usage())
    assert r["utilization"] == 1.0
    assert r["energy_wh"] == pytest.approx((2 * 4.26 + 0.392) * 1.1)
    assert r["co2_g"] == pytest.approx(r["energy_wh"] / 1000 * 679)


def test_idle_cpu_still_uses_power():
    idle = price(usage(cpu_seconds=0.0))
    busy = price(usage())
    assert 0 < idle["energy_wh"] < busy["energy_wh"]


def test_clean_region_has_less_co2_same_energy():
    r = price(usage())
    assert r["co2_g_clean_region"] < r["co2_g"] / 10


def test_spot_does_not_change_carbon():
    assert price(usage(pool="spot"))["co2_g"] == price(usage(pool="on-demand"))["co2_g"]


def test_dead_attempt_estimate():
    t = datetime(2026, 12, 14, 12, 0, 0)
    # redelivered 35 s later: ran ~5 s before it died
    assert dead_attempt_seconds(t, t + timedelta(seconds=35), 9.0) == pytest.approx(5.0)
    # never counts more than one full render
    assert dead_attempt_seconds(t, t + timedelta(seconds=300), 9.0) == 9.0
    assert dead_attempt_seconds(t, None, 9.0) is None
