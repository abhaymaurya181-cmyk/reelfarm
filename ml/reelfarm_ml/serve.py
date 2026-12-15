"""Predictor: serves the render-time model that holds the @champion alias.

  uvicorn reelfarm_ml.serve:app --port 8080

POST /predict  seconds per frame for a job that hasn't run yet
GET  /healthz  ready once a champion is loaded
GET  /metrics  Prometheus

Every 30 s it asks MLflow which version is @champion and swaps models when
that changes, so promoting a model (make train) needs no redeploy. If MLflow is
down, the last loaded model keeps serving.
"""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager

import mlflow
import pandas as pd
from fastapi import FastAPI, HTTPException, Response
from mlflow import MlflowClient
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest
from pydantic import BaseModel, Field

from . import data
from .train import ALIAS, MODEL_NAME

log = logging.getLogger("predictor")
REFRESH_SECONDS = float(os.environ.get("REFRESH_SECONDS", "30"))

VERSION = Gauge("reelfarm_predictor_model_version", "Model version being served (0: none)")
PREDICTIONS = Counter("reelfarm_predictor_requests_total", "Prediction requests", ["result"])
LATENCY = Histogram("reelfarm_predictor_seconds", "Time to answer /predict")

state: dict = {"model": None, "version": None}


def refresh() -> None:
    """Load the champion if it changed. Blocking: run in a thread."""
    mv = MlflowClient().get_model_version_by_alias(MODEL_NAME, ALIAS)
    if mv.version == state["version"]:
        return
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}/{mv.version}")
    # Warm up: the first predict is slow (lazy imports, schema checks). Under a
    # busy CPU it once took > 3 s and the API's estimate timed out.
    model.predict(pd.DataFrame([dict.fromkeys(data.MODEL_FEATURES, 1.0)]))
    state.update(model=model, version=mv.version)  # swap only after a full load
    VERSION.set(int(mv.version))
    log.warning("serving %s v%s", MODEL_NAME, mv.version)


async def refresher() -> None:
    while True:
        try:
            await asyncio.to_thread(refresh)
        except Exception as e:  # no champion yet, or MLflow down: keep what we have
            log.warning("champion refresh failed: %s", str(e)[:200])
        await asyncio.sleep(REFRESH_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(refresher())
    yield
    task.cancel()


app = FastAPI(title="ReelFarm predictor", version="0.2.1", lifespan=lifespan)


class PredictIn(BaseModel):
    scene: dict = Field(description="the scene's <scene>.json facts")
    samples: int = Field(ge=1, le=4096)
    resolution_pct: int = Field(100, ge=10, le=100)
    frame_start: int = Field(ge=1)
    frame_end: int = Field(ge=1)
    sharing_workers: float = Field(ge=1, description="frames expected to render at once")


class PredictOut(BaseModel):
    model: str
    model_version: str
    seconds: list[float]  # one per frame, in order


@app.post("/predict", response_model=PredictOut)
def predict(body: PredictIn) -> PredictOut:
    model, version = state["model"], state["version"]
    if model is None:
        PREDICTIONS.labels("no_model").inc()
        raise HTTPException(503, "no champion model loaded yet: run make train")
    n = body.frame_end - body.frame_start + 1
    if not 1 <= n <= 10_000:
        raise HTTPException(422, "1 to 10000 frames")
    started = time.perf_counter()
    try:
        rows = [data.model_inputs(body.scene, body.samples, body.resolution_pct, f, body.sharing_workers)
                for f in range(body.frame_start, body.frame_end + 1)]
        X = pd.DataFrame(rows)[data.MODEL_FEATURES].astype("float64")
    except (KeyError, TypeError, ValueError) as e:
        PREDICTIONS.labels("bad_scene").inc()
        raise HTTPException(422, f"scene facts incomplete: {e}") from e
    seconds = [round(float(s), 3) for s in model.predict(X)]
    LATENCY.observe(time.perf_counter() - started)
    PREDICTIONS.labels("ok").inc()
    return PredictOut(model=MODEL_NAME, model_version=str(version), seconds=seconds)


@app.get("/healthz")
def healthz() -> dict:
    if state["model"] is None:
        raise HTTPException(503, "no model")
    return {"model": MODEL_NAME, "version": state["version"]}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
