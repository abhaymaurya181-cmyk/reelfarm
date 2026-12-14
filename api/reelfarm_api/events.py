"""Apply worker events to frame and job state.

A frame can be delivered more than once (a worker died, the frame was
redelivered), and events can arrive late. So every rule here is idempotent and
never moves a frame backwards: a late "started" cannot undo a "done".
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import Frame, Job

FINAL = {"done", "failed"}


def next_frame_status(current: str, event_type: str, final_failure: bool) -> str:
    """Pure state machine for one frame. Kept separate so it is easy to test."""
    if current == "done":
        return "done"  # done is terminal: nothing can undo it
    if event_type == "started":
        return "rendering" if current != "failed" else current
    if event_type == "done":
        return "done"
    if event_type == "failed":
        return "failed" if final_failure else "queued"  # not final: it will be retried
    return current


def parse_ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def apply_event(session: AsyncSession, ev: dict) -> None:
    frame = await session.get(Frame, (ev["job_id"], ev["frame"]))
    if frame is None:
        return  # unknown frame (e.g. job deleted): ignore
    job = await session.get(Job, ev["job_id"])

    new_status = next_frame_status(frame.status, ev["type"], ev.get("final", False))
    if new_status == frame.status and frame.status in FINAL:
        return  # duplicate or late event for a finished frame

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


async def update_job_status(session: AsyncSession, job: Job) -> None:
    rows = await session.execute(
        select(Frame.status, func.count()).where(Frame.job_id == job.id).group_by(Frame.status)
    )
    counts = dict(rows.all())
    total = sum(counts.values())
    finished = counts.get("done", 0) + counts.get("failed", 0)
    if total and finished == total:
        job.status = "failed" if counts.get("failed") else "done"
        job.finished_at = job.finished_at or func.now()
