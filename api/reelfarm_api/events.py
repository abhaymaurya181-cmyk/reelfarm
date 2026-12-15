"""Apply worker events to frame and job state.

A frame can be delivered more than once (a worker died, the frame was
redelivered), and events can arrive late. So every rule here is idempotent and
never moves a frame backwards: a late "started" cannot undo a "done", and an
event from an older attempt cannot change a newer one (only its "done" counts).

Every delivery is also kept in `attempts`, so wasted work is visible.
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import metrics
from .costing import dead_attempts, price
from .models import Attempt, Frame, Job

FINAL = {"done", "failed"}


def next_frame_status(current: str, event_type: str, final_failure: bool,
                      stale: bool = False) -> str:
    """Pure state machine for one frame. Kept separate so it is easy to test.

    `stale` means the event comes from an older attempt than the newest one seen.
    """
    if current == "done":
        return "done"  # done is terminal: nothing can undo it
    if stale and event_type != "done":
        return current  # an old attempt's start/failure says nothing about the newest one
    if event_type == "started":
        return "rendering" if current != "failed" else current
    if event_type == "done":
        return "done"
    if event_type == "failed":
        return "failed" if final_failure else "queued"  # not final: it will be retried
    return current


def parse_ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def record_attempt(session: AsyncSession, ev: dict, counted: bool) -> dict:
    """Upsert the row for this delivery. Events for one attempt can repeat.

    Returns what is new, for metrics: {"retry": bool, "wasted_seconds": float,
    "price": dict | None, "pool": str, "counted": bool}.
    """
    key = (ev["job_id"], ev["frame"], ev.get("attempt", 0))
    news = {"retry": False, "wasted_seconds": 0.0, "price": None, "pool": "unknown", "counted": counted}
    row = await session.get(Attempt, key)
    if row is None:
        row = Attempt(job_id=key[0], frame=key[1], attempt=key[2], status="started")
        session.add(row)
        news["retry"] = key[2] > 1
    row.node = ev.get("node", row.node)
    row.pod = ev.get("pod", row.pod)
    for k in ("pool", "instance_type", "region", "cpu_request", "memory_request_gb"):
        setattr(row, k, ev.get(k, getattr(row, k)))
    news["pool"] = row.pool or "unknown"
    if ev["type"] == "started":
        row.started_at = row.started_at or parse_ts(ev.get("ts"))
        return news
    if row.status in FINAL:
        return news  # duplicate done/failed for this attempt
    row.status = ev["type"]
    row.finished_at = parse_ts(ev.get("ts"))
    if ev["type"] == "done":
        row.wall_seconds = ev.get("wall_seconds")
        row.cpu_seconds = ev.get("cpu_seconds")
        row.sharing_workers = ev.get("sharing_workers")
        row.counted = counted
        if not counted:
            news["wasted_seconds"] = row.wall_seconds or 0.0  # rendered twice
        usage = row.usage(row.wall_seconds or 0.0, row.cpu_seconds)
    else:
        row.error = ev.get("error")
        if row.started_at and row.finished_at:
            news["wasted_seconds"] = (row.finished_at - row.started_at).total_seconds()
        usage = row.usage(news["wasted_seconds"], None)  # CPU use unknown: model default
    p = price(usage)
    row.cost_usd, row.on_demand_usd = p["cost_usd"], p["on_demand_usd"]
    row.energy_wh, row.co2_g = p["energy_wh"], p["co2_g"]
    news["price"] = p
    return news


async def apply_event(session: AsyncSession, ev: dict) -> dict:
    frame = await session.get(Frame, (ev["job_id"], ev["frame"]))
    if frame is None:
        return {"retry": False, "wasted_seconds": 0.0, "price": None}  # unknown frame (e.g. job deleted)
    job = await session.get(Job, ev["job_id"])

    attempt = ev.get("attempt", 0)
    stale = attempt < frame.attempts
    first_done = ev["type"] == "done" and frame.status != "done"
    news = await record_attempt(session, ev, counted=first_done)
    if first_done:
        # Earlier attempts that never reported back died with their worker or
        # node. Their waste is known only now (it is capped by this render).
        rows = (await session.execute(
            select(Attempt).where(Attempt.job_id == ev["job_id"], Attempt.frame == ev["frame"])
            .order_by(Attempt.attempt))).scalars().all()
        news["dead"] = [(a.pool or "unknown", secs, p)
                        for a, secs, p in dead_attempts(rows, ev.get("wall_seconds"))]

    new_status = next_frame_status(frame.status, ev["type"], ev.get("final", False), stale)
    if new_status == frame.status and (frame.status in FINAL or stale):
        await session.flush()
        return news  # duplicate, late or stale event: only the attempt row changed

    frame.status = new_status
    frame.attempts = max(frame.attempts, ev.get("attempt", 0))
    frame.node = ev.get("node", frame.node)
    frame.pod = ev.get("pod", frame.pod)

    if ev["type"] == "started":
        frame.started_at = parse_ts(ev.get("ts"))
        if job.started_at is None:
            job.started_at = frame.started_at
            job.status = "running"
    elif ev["type"] == "done":
        frame.wall_seconds = ev.get("wall_seconds")
        frame.cpu_seconds = ev.get("cpu_seconds")
        frame.output_key = ev.get("output_key")
        frame.finished_at = parse_ts(ev.get("ts"))
        frame.error = None
    elif ev["type"] == "failed":
        frame.error = ev.get("error")
        if new_status == "failed":
            frame.finished_at = parse_ts(ev.get("ts"))

    await session.flush()
    await update_job_status(session, job)
    return news


async def update_job_status(session: AsyncSession, job: Job) -> None:
    rows = await session.execute(
        select(Frame.status, func.count()).where(Frame.job_id == job.id).group_by(Frame.status)
    )
    counts = dict(rows.all())
    total = sum(counts.values())
    finished = counts.get("done", 0) + counts.get("failed", 0)
    if total and finished == total:
        was = job.status
        job.status = "failed" if counts.get("failed") else "done"
        job.finished_at = job.finished_at or func.now()
        if job.status == "done" and was != "done" and job.predicted_seconds:
            await judge_prediction(session, job)


async def judge_prediction(session: AsyncSession, job: Job) -> None:
    """Compare the estimate made at submit with what the kept frames took."""
    actual = await session.scalar(select(func.sum(Attempt.wall_seconds)).where(
        Attempt.job_id == job.id, Attempt.counted, Attempt.status == "done"))
    if not actual:
        return
    v = job.model_version or "unknown"
    metrics.PREDICTION_ERROR.labels(v).observe(abs(actual - job.predicted_seconds) / actual)
    metrics.PREDICTION_BIAS.labels(v).observe(actual / job.predicted_seconds)
