"""Train the render-time model, track it in MLflow, promote it if it earns it.

  python -m reelfarm_ml.train                 # rows from Postgres (DATABASE_URL)
  python -m reelfarm_ml.train --csv data.csv  # rows from a file (tests, offline)

Every run registers a new version of the "render-time" model. It gets the
"champion" alias (what the predictor serves) only if it passes the gate on
held-out scenes, which no model ever trains on (data.is_test_scene):
  1. it beats the baseline (seconds ~ samples x pixels, a straight line), and
  2. it beats the current champion on the same scenes.
Metric: MAPE, the mean of |predicted - actual| / actual. Render times span 2 s
to 90 s, so being 20% off matters as much on a short frame as on a long one.
"""

import argparse
import hashlib
import os
import sys
import tempfile
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
from mlflow import MlflowClient
from mlflow.models import infer_signature
from sklearn.compose import TransformedTargetRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_absolute_percentage_error
from sklearn.model_selection import GroupKFold

from . import data

MODEL_NAME = "render-time"
ALIAS = "champion"
# MLflow saves scikit-learn models with skops, which refuses types it can't
# check. HistGradientBoosting's trees are one; the only models in this registry
# are the ones this job trains, so we trust exactly that type and nothing more.
TRUSTED_TYPES = ["sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor"]
EXPERIMENT = "render-time"
PARAMS = {"learning_rate": 0.05, "max_iter": 400, "max_leaf_nodes": 15, "min_samples_leaf": 10,
          "l2_regularization": 1.0, "random_state": 0}


def load_postgres(url: str) -> pd.DataFrame:
    import psycopg2
    import psycopg2.extras
    with psycopg2.connect(url) as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(data.QUERY)
        rows = [data.flatten(r) for r in cur.fetchall()]
    return pd.DataFrame(rows)


def load(csv: str | None) -> pd.DataFrame:
    df = pd.read_csv(csv) if csv else load_postgres(os.environ["DATABASE_URL"])
    if df.empty:
        sys.exit("no training rows: run make sweep first")
    # All floats: the model's input schema then accepts any number the
    # predictor sends (MLflow rejects a float in an integer column).
    for c in data.MODEL_FEATURES + [data.TARGET]:
        df[c] = pd.to_numeric(df[c]).astype("float64")
    return df


def candidate() -> TransformedTargetRegressor:
    # Learn log(seconds): errors become relative, and a tree's leaves average
    # ratios instead of being pulled around by the slowest frames.
    return TransformedTargetRegressor(regressor=HistGradientBoostingRegressor(**PARAMS),
                                      func=np.log, inverse_func=np.exp)


def baseline_fit(train: pd.DataFrame) -> LinearRegression:
    return LinearRegression().fit(train[["work"]], train[data.TARGET])


def scores(y, pred, prefix: str) -> dict:
    return {f"{prefix}_mape": float(mean_absolute_percentage_error(y, pred)),
            f"{prefix}_mae_seconds": float(mean_absolute_error(y, pred))}


def champion_mape(client: MlflowClient, test: pd.DataFrame) -> tuple[str | None, float | None]:
    """The current champion's MAPE on today's held-out scenes (None: no champion)."""
    try:
        mv = client.get_model_version_by_alias(MODEL_NAME, ALIAS)
    except mlflow.exceptions.MlflowException:
        return None, None
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}@{ALIAS}")
    pred = model.predict(test[data.MODEL_FEATURES])
    return mv.version, float(mean_absolute_percentage_error(test[data.TARGET], pred))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--csv", help="read rows from this CSV instead of Postgres")
    p.add_argument("--no-promote", action="store_true", help="register, but never move the alias")
    a = p.parse_args(argv)

    df = load(a.csv)
    test_mask = df["scene_key"].map(data.is_test_scene)
    train, test = df[~test_mask], df[test_mask]
    X, y = train[data.MODEL_FEATURES], train[data.TARGET]
    csv_bytes = df.to_csv(index=False).encode()
    digest = hashlib.sha256(csv_bytes).hexdigest()[:12]

    mlflow.set_experiment(EXPERIMENT)
    client = MlflowClient()
    with mlflow.start_run() as run:
        mlflow.log_params({**PARAMS, "model": "HistGradientBoosting on log(seconds)",
                           "features": ",".join(data.MODEL_FEATURES), "dataset_sha256": digest,
                           "rows_train": len(train), "rows_test": len(test),
                           "scenes_train": train["scene_key"].nunique(),
                           "test_scenes": ",".join(sorted(test["scene_key"].unique()))})
        mlflow.log_input(mlflow.data.from_pandas(df, name="renders", targets=data.TARGET),
                         context="training")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "renders.csv").write_bytes(csv_bytes)
            mlflow.log_artifact(str(Path(tmp, "renders.csv")), "data")

        # Cross-validation on the training scenes only, grouped by scene:
        # how stable the model is, before we look at the held-out scenes once.
        cv = []
        for tr, va in GroupKFold(n_splits=5).split(X, y, groups=train["scene_key"]):
            m = candidate().fit(X.iloc[tr], y.iloc[tr])
            cv.append(mean_absolute_percentage_error(y.iloc[va], m.predict(X.iloc[va])))

        model = candidate().fit(X, y)
        base = baseline_fit(train)
        metrics = {"cv_mape": float(np.mean(cv)), "cv_mape_std": float(np.std(cv)),
                   **scores(test[data.TARGET], model.predict(test[data.MODEL_FEATURES]), "test"),
                   **scores(test[data.TARGET], base.predict(test[["work"]]), "baseline_test")}
        champ_version, champ = champion_mape(client, test)
        if champ is not None:
            metrics["champion_test_mape"] = champ

        beats_baseline = metrics["test_mape"] < metrics["baseline_test_mape"]
        beats_champion = champ is None or metrics["test_mape"] < champ
        passed = beats_baseline and beats_champion
        mlflow.log_metrics(metrics)
        mlflow.set_tags({"gate": "passed" if passed else "failed",
                         "gate.beats_baseline": str(beats_baseline),
                         "gate.beats_champion": str(beats_champion)})

        info = mlflow.sklearn.log_model(
            model, name="model", registered_model_name=MODEL_NAME,
            signature=infer_signature(X, model.predict(X)), input_example=X.head(3),
            skops_trusted_types=TRUSTED_TYPES)
        version = info.registered_model_version
        client.set_model_version_tag(MODEL_NAME, version, "gate", "passed" if passed else "failed")
        client.set_model_version_tag(MODEL_NAME, version, "test_mape", f"{metrics['test_mape']:.4f}")
        promoted = passed and not a.no_promote
        if promoted:
            client.set_registered_model_alias(MODEL_NAME, ALIAS, version)

    print(f"run {run.info.run_id}: {len(train)} train rows, {len(test)} test rows "
          f"({test['scene_key'].nunique()} unseen scenes), dataset {digest}")
    print(f"  cv MAPE (train scenes)  {metrics['cv_mape']:.1%} ± {metrics['cv_mape_std']:.1%}")
    print(f"  baseline, unseen scenes {metrics['baseline_test_mape']:.1%}")
    if champ is not None:
        print(f"  champion v{champ_version}, unseen    {champ:.1%}")
    print(f"  this model, unseen      {metrics['test_mape']:.1%}  "
          f"(MAE {metrics['test_mae_seconds']:.1f} s)")
    print(f"{MODEL_NAME} v{version}: gate {'PASSED' if passed else 'FAILED'}"
          + (f" -> @{ALIAS}" if promoted else " (not promoted)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
