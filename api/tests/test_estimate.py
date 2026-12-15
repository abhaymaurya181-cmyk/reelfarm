import asyncio
import json

import httpx
import pytest

from reelfarm_api import costing, estimate


def test_plan_spreads_frames_over_workers():
    p = estimate.plan([10.0] * 12)  # 12 frames, 10 s each
    assert p["workers"] == 6                       # KEDA's max
    assert p["compute_seconds"] == 120
    assert p["wall_seconds"] == 10 + 120 / 6       # scale-up + 2 rounds
    assert 0 < p["spot_usd"] < p["on_demand_usd"]


def test_few_frames_use_few_workers():
    assert estimate.plan([5.0, 5.0])["workers"] == 2


def test_cost_matches_the_cost_model():
    # 1 hour of compute on a 2-vCPU / 1 GB worker, on-demand, priced like a real attempt.
    expected = costing.price(costing.Usage("on-demand", None, None, 2, 1, 3600.0, None))["cost_usd"]
    assert estimate.plan([3600.0])["on_demand_usd"] == pytest.approx(expected)


def test_predict_sends_expected_sharing():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        return httpx.Response(200, json={"model": "render-time", "model_version": "3", "seconds": [1.0] * 20})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await estimate.predict(client, {"objects": 1}, 16, 50, 1, 20)

    out = asyncio.run(go())
    assert out["model_version"] == "3"
    assert seen["sharing_workers"] == 6 and seen["resolution_pct"] == 50
