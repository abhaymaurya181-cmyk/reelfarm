"""ReelFarm job API.

POST /jobs        submit a render job (scene + frame range + samples + resolution)
POST /estimate    how long and how much, before submitting (render-time model)
GET  /jobs        list jobs with progress
GET  /jobs/{id}   one job with every frame
GET  /jobs/{id}/attempts  every delivery of every frame, incl. wasted re-renders
GET  /jobs/{id}/cost      cost, spot savings, energy and CO2 (docs/METHODOLOGY.md)
GET  /jobs/{id}/frames/{n}/image  the rendered PNG (streamed from S3)
GET  /scenes              .blend files you can render
GET  /metrics     Prometheus metrics
"""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
import nats
from fastapi import FastAPI, HTTPException, Response
from prometheus_client import make_asgi_app
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, text

from . import cost_report, estimate, metrics, queue, storage, tracing
from .config import settings
from .db import Session, engine
from .models import Attempt, Frame, Job

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    nc = await nats.connect(settings.nats_url, name="reelfarm-api", max_reconnect_attempts=-1)
    js = nc.jetstream()
    await queue.ensure_streams(js)
    stop = asyncio.Event()
    recorder = asyncio.create_task(queue.record_events(js, stop))
    app.state.nc, app.state.js = nc, js
    app.state.http = httpx.AsyncClient()
    yield
    await app.state.http.aclose()
    stop.set()
    await recorder
    await nc.drain()
    await engine.dispose()


app = FastAPI(title="ReelFarm", version="0.9.1", lifespan=lifespan)
app.mount("/metrics", make_asgi_app())
tracing.setup(app, engine)


class JobIn(BaseModel):
    scene: str = Field(examples=["demo-c3.blend"], description="key in the scenes bucket")
    frame_start: int = Field(1, ge=1)
    frame_end: int = Field(ge=1)
    samples: int = Field(16, ge=1, le=4096)
    resolution_pct: int = Field(100, ge=10, le=100, description="percent of the scene's resolution")

    @model_validator(mode="after")
    def check_range(self):
        if self.frame_end < self.frame_start:
            raise ValueError("frame_end must be >= frame_start")
        if self.frame_end - self.frame_start + 1 > settings.max_frames_per_job:
            raise ValueError(f"at most {settings.max_frames_per_job} frames per job")
        return self


class FrameOut(BaseModel):
    frame: int
    status: str
    attempts: int
    node: str | None
    wall_seconds: float | None
    cpu_seconds: float | None
    output_key: str | None
    error: str | None


class JobOut(BaseModel):
    id: uuid.UUID
    scene: str
    frame_start: int
    frame_end: int
    samples: int
    resolution_pct: int
    predicted_seconds: float | None = None
    model_version: str | None = None
    status: str
    progress: dict[str, int]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    frames: list[FrameOut] | None = None


class AttemptOut(BaseModel):
    frame: int
    attempt: int
    status: str      # started (never finished: the worker died) | done | failed
    counted: bool    # true for the one result we kept
    node: str | None
    pod: str | None
    wall_seconds: float | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    pool: str | None
    cost_usd: float | None
    co2_g: float | None

    model_config = {"from_attributes": True}


async def progress_for(session, job_ids) -> dict:
    rows = await session.execute(
        select(Frame.job_id, Frame.status, func.count())
        .where(Frame.job_id.in_(job_ids)).group_by(Frame.job_id, Frame.status)
    )
    out: dict = {}
    for job_id, status, n in rows.all():
        out.setdefault(job_id, {"queued": 0, "rendering": 0, "done": 0, "failed": 0})[status] = n
    return out


def to_out(job: Job, progress: dict, frames=None) -> JobOut:
    return JobOut(
        id=job.id, scene=job.scene_key, frame_start=job.frame_start, frame_end=job.frame_end,
        samples=job.samples, resolution_pct=job.resolution_pct, status=job.status,
        predicted_seconds=job.predicted_seconds, model_version=job.model_version,
        progress={**progress, "total": job.frame_end - job.frame_start + 1},
        created_at=job.created_at, started_at=job.started_at, finished_at=job.finished_at,
        frames=[FrameOut.model_validate(f, from_attributes=True) for f in frames] if frames is not None else None,
    )


class EstimateOut(BaseModel):
    model_version: str
    frames: int
    workers: int = Field(description="workers expected to render at once")
    seconds_per_frame: float
    compute_seconds: float = Field(description="sum over frames: what is paid for")
    wall_seconds: float = Field(description="submit to last frame, incl. scale-from-zero")
    spot_usd: float
    on_demand_usd: float


async def try_predict(features: dict | None, body: JobIn) -> dict | None:
    """The predictor's answer, or None. An estimate never blocks a job."""
    if not features or not settings.predictor_url:
        return None
    try:
        out = await estimate.predict(app.state.http, features, body.samples, body.resolution_pct,
                                     body.frame_start, body.frame_end)
        metrics.ESTIMATES.labels("ok").inc()
        return out
    except Exception as e:
        metrics.ESTIMATES.labels("failed").inc()
        logging.getLogger(__name__).warning("estimate failed: %s %s", type(e).__name__, str(e)[:200])
        return None


@app.post("/estimate", response_model=EstimateOut)
async def estimate_job(body: JobIn) -> EstimateOut:
    features = await asyncio.to_thread(storage.scene_features, body.scene)  # JobIn checked the range
    if not features:
        raise HTTPException(404, "no estimate: this scene has no features file")
    predicted = await try_predict(features, body)
    if predicted is None:
        raise HTTPException(503, "no estimate: the predictor is unavailable")
    return EstimateOut(model_version=predicted["model_version"], **estimate.plan(predicted["seconds"]))


@app.post("/jobs", status_code=201, response_model=JobOut)
async def create_job(body: JobIn) -> JobOut:
    frames = range(body.frame_start, body.frame_end + 1)
    features = await asyncio.to_thread(storage.scene_features, body.scene)
    predicted = await try_predict(features, body)
    async with Session.begin() as session:
        job = Job(scene_key=body.scene, frame_start=body.frame_start,
                  frame_end=body.frame_end, samples=body.samples,
                  resolution_pct=body.resolution_pct, scene_features=features,
                  predicted_seconds=sum(predicted["seconds"]) if predicted else None,
                  model_version=predicted["model_version"] if predicted else None)
        session.add(job)
        await session.flush()
        session.add_all(Frame(job_id=job.id, frame=f) for f in frames)
    # Rows are committed first, then frames are queued. If publishing fails here
    # the job stays "queued" (an outbox table would close this gap; see progress.md).
    await queue.publish_frames(app.state.js, str(job.id), job.scene_key, job.samples, frames,
                               job.resolution_pct)
    metrics.JOBS.inc()
    return to_out(job, {"queued": len(frames), "rendering": 0, "done": 0, "failed": 0})


@app.get("/jobs", response_model=list[JobOut])
async def list_jobs(limit: int = 20) -> list[JobOut]:
    async with Session() as session:
        jobs = (await session.scalars(select(Job).order_by(Job.created_at.desc()).limit(limit))).all()
        prog = await progress_for(session, [j.id for j in jobs])
    return [to_out(j, prog.get(j.id, {})) for j in jobs]


@app.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID) -> JobOut:
    async with Session() as session:
        job = await session.get(Job, job_id)
        if job is None:
            raise HTTPException(404, "job not found")
        frames = (await session.scalars(select(Frame).where(Frame.job_id == job_id).order_by(Frame.frame))).all()
        prog = await progress_for(session, [job_id])
    return to_out(job, prog.get(job_id, {}), frames)


@app.get("/jobs/{job_id}/attempts", response_model=list[AttemptOut])
async def get_attempts(job_id: uuid.UUID) -> list[AttemptOut]:
    async with Session() as session:
        if await session.get(Job, job_id) is None:
            raise HTTPException(404, "job not found")
        rows = (await session.scalars(
            select(Attempt).where(Attempt.job_id == job_id).order_by(Attempt.frame, Attempt.attempt)
        )).all()
    return [AttemptOut.model_validate(r) for r in rows]


class FrameCost(BaseModel):
    frame: int
    attempts: int
    node: str | None
    pool: str | None
    cost_usd: float
    wasted_usd: float
    energy_wh: float
    co2_g: float


class CostModelInfo(BaseModel):
    as_of: str
    region: str
    clean_region: str
    grid_g_per_kwh: dict[str, float]
    methodology: str


class PoolCost(BaseModel):
    attempts: int
    cost_usd: float


class JobCost(BaseModel):
    job_id: str
    frames_done: int
    total_usd: float
    kept_usd: float
    wasted_usd: float
    on_demand_usd: float
    spot_savings_usd: float
    spot_savings_pct: float
    usd_per_frame: float | None
    energy_wh: float
    co2_g: float
    co2_g_per_frame: float | None
    co2_g_in_clean_region: float
    estimated_attempts: int
    by_pool: dict[str, PoolCost]
    model: CostModelInfo
    frames: list[FrameCost]


@app.get("/jobs/{job_id}/cost", response_model=JobCost)
async def get_cost(job_id: uuid.UUID) -> dict:
    async with Session() as session:
        if await session.get(Job, job_id) is None:
            raise HTTPException(404, "job not found")
        rows = (await session.scalars(select(Attempt).where(Attempt.job_id == job_id))).all()
    return {"job_id": str(job_id), **cost_report.build(list(rows))}


@app.get("/jobs/{job_id}/frames/{frame}/image")
async def get_frame_image(job_id: uuid.UUID, frame: int) -> Response:
    async with Session() as session:
        row = await session.get(Frame, (job_id, frame))
    if row is None or row.status != "done" or not row.output_key:
        raise HTTPException(404, "frame not rendered")
    body = await asyncio.to_thread(storage.read_frame, row.output_key)
    # The output key is fixed per frame and "done" is final, so the image never changes.
    return Response(body, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


class SceneOut(BaseModel):
    key: str
    size: int
    features: dict | None = None  # from "<scene>.json"; the render-time model uses them


@app.get("/scenes", response_model=list[SceneOut])
async def list_scenes() -> list[SceneOut]:
    def load():
        return [SceneOut(**s, features=storage.scene_features(s["key"])) for s in storage.list_scenes()]
    return await asyncio.to_thread(load)


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/readyz")
async def readyz() -> dict:
    async with Session() as session:
        await session.execute(text("select 1"))
    if not app.state.nc.is_connected:
        raise HTTPException(503, "nats not connected")
    return {"ok": True}
