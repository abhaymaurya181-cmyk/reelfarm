from pathlib import Path

import pytest
from mlflow import MlflowClient

from reelfarm_ml import train

CSV = Path(__file__).resolve().parents[1] / "data" / "renders.csv"


@pytest.fixture
def tracking(tmp_path, monkeypatch):
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path}/mlflow.db")
    monkeypatch.chdir(tmp_path)  # local artifact store lands in tmp_path


def test_first_model_becomes_champion_and_a_tie_does_not(tracking):
    assert train.main(["--csv", str(CSV)]) == 0
    client = MlflowClient()
    v1 = client.get_model_version_by_alias(train.MODEL_NAME, train.ALIAS)
    assert str(v1.version) == "1" and v1.tags["gate"] == "passed"
    assert float(v1.tags["test_mape"]) < 0.2

    assert train.main(["--csv", str(CSV)]) == 0  # same data, same seed: no better
    assert client.get_model_version(train.MODEL_NAME, "2").tags["gate"] == "failed"
    assert str(client.get_model_version_by_alias(train.MODEL_NAME, train.ALIAS).version) == "1"
