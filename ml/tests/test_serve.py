from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reelfarm_ml import serve, train

CSV = Path(__file__).resolve().parents[1] / "data" / "renders.csv"
SCENE = {"resolution_x": 640, "resolution_y": 360, "frames": 100, "objects": 9, "triangles": 5000,
         "vertices": 2600, "lights": 2, "materials": 6, "metallic_materials": 1}
BODY = {"scene": SCENE, "samples": 16, "resolution_pct": 100, "frame_start": 1, "frame_end": 4,
        "sharing_workers": 4}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/mlflow.db")
    monkeypatch.chdir(tmp_path)
    serve.state.update(model=None, version=None)
    return TestClient(serve.app)


def test_no_champion_means_503(client):
    assert client.post("/predict", json=BODY).status_code == 503
    assert client.get("/healthz").status_code == 503


def test_serves_the_champion(client):
    train.main(["--csv", str(CSV)])
    serve.refresh()
    r = client.post("/predict", json=BODY)
    assert r.status_code == 200
    out = r.json()
    assert out["model_version"] == "1" and len(out["seconds"]) == 4
    assert all(1 < s < 120 for s in out["seconds"])
    # More samples, more time: the model got the basics right.
    more = client.post("/predict", json={**BODY, "samples": 64}).json()["seconds"]
    assert sum(more) > 2 * sum(out["seconds"])


def test_incomplete_scene_is_422(client):
    train.main(["--csv", str(CSV)])
    serve.refresh()
    assert client.post("/predict", json={**BODY, "scene": {"objects": 1}}).status_code == 422
