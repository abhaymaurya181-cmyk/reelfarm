"""NATS JetStream: streams, publishing frames, and recording worker events.

FRAMES  (work queue)  render.frames         one message per frame, each goes to one worker
EVENTS  (limits, 7d)  render.events.<job>   started / done / failed, from workers
"""

import asyncio
import json
import logging
from datetime import datetime, timezone

import nats
from nats.js import JetStreamContext
from nats.js.api import (
    AckPolicy, ConsumerConfig, RetentionPolicy, StorageType, StreamConfig,
)
from nats.js.errors import NotFoundError

from opentelemetry.trace import SpanKind

from . import metrics, tracing
from .db import Session
from .events import apply_event, parse_ts

log = logging.getLogger("reelfarm.queue")

FRAMES_STREAM, FRAMES_SUBJECT, WORKERS_CONSUMER = "FRAMES", "render.frames", "workers"
EVENTS_STREAM, EVENTS_SUBJECTS, RECORDER_CONSUMER = "EVENTS", "render.events.>", "api-recorder"

# A worker must ack (or say "in progress") within ACK_WAIT, or the frame is
# redelivered to another worker. Workers heartbeat every 10 s while rendering.
ACK_WAIT_SECONDS = 30
MAX_DELIVER = 5


async def ensure_streams(js: JetStreamContext) -> None:
    """Create or update streams and consumers. Safe to run on every start."""
    streams = [
        StreamConfig(name=FRAMES_STREAM, subjects=[FRAMES_SUBJECT],
                     retention=RetentionPolicy.WORK_QUEUE, storage=StorageType.FILE,
                     duplicate_window=600),
        StreamConfig(name=EVENTS_STREAM, subjects=[EVENTS_SUBJECTS],
                     retention=RetentionPolicy.LIMITS, storage=StorageType.FILE,
                     max_age=7 * 24 * 3600),
    ]
    for cfg in streams:
        try:
            await js.stream_info(cfg.name)
            await js.update_stream(cfg)
        except NotFoundError:
            await js.add_stream(cfg)

    await js.add_consumer(FRAMES_STREAM, ConsumerConfig(
        durable_name=WORKERS_CONSUMER, ack_policy=AckPolicy.EXPLICIT,
        ack_wait=ACK_WAIT_SECONDS, max_deliver=MAX_DELIVER, max_ack_pending=1000,
    ))
    await js.add_consumer(EVENTS_STREAM, ConsumerConfig(
        durable_name=RECORDER_CONSUMER, ack_policy=AckPolicy.EXPLICIT, ack_wait=30,
    ))


async def publish_frames(js: JetStreamContext, job_id: str, scene_key: str,
                         samples: int, frames: range, resolution_pct: int = 100) -> None:
    for f in frames:
        body = {"job_id": job_id, "frame": f, "scene_key": scene_key, "samples": samples,
                "resolution_pct": resolution_pct}
        # One span per frame: the worker's spans for this frame hang under it.
        with tracing.tracer.start_as_current_span(
            "nats.publish", kind=SpanKind.PRODUCER,
            attributes={"messaging.system": "nats", "messaging.destination.name": FRAMES_SUBJECT,
                        "job.id": job_id, "frame": f},
        ):
            # Msg-Id lets JetStream drop duplicates if we retry a publish;
            # traceparent carries this span to the worker.
            headers = tracing.inject({"Nats-Msg-Id": f"{job_id}:{f}"})
            await js.publish(FRAMES_SUBJECT, json.dumps(body).encode(), headers=headers)
        metrics.FRAMES.inc()


async def record_events(js: JetStreamContext, stop: asyncio.Event) -> None:
    """Background loop: read worker events and apply them to Postgres."""
    sub = await js.pull_subscribe(EVENTS_SUBJECTS, durable=RECORDER_CONSUMER, stream=EVENTS_STREAM)
    while not stop.is_set():
        try:
            msgs = await sub.fetch(50, timeout=1)
        except (TimeoutError, nats.errors.TimeoutError):
            continue
        for msg in msgs:
            try:
                ev = json.loads(msg.data)
                with tracing.tracer.start_as_current_span(
                    "event.record", context=tracing.extract(msg.headers), kind=SpanKind.CONSUMER,
                    attributes={"event.type": ev.get("type", ""), "frame": ev.get("frame", 0),
                                "attempt": ev.get("attempt", 0)},
                ):
                    async with Session.begin() as session:
                        news = await apply_event(session, ev)
                await msg.ack()  # ack only after the database commit
                # Metrics only after the commit, so a retried event is not counted twice.
                metrics.EVENTS.labels(ev["type"]).inc()
                if news["retry"]:
                    metrics.RETRIES.inc()
                if news["wasted_seconds"]:
                    metrics.WASTED.inc(news["wasted_seconds"])
                for pool, secs, p in news.get("dead", []):  # killed attempts, estimated
                    metrics.WASTED.inc(secs)
                    metrics.COST.labels(pool, "wasted").inc(p["cost_usd"])
                    metrics.ON_DEMAND_COST.labels(pool).inc(p["on_demand_usd"])
                    metrics.ENERGY.labels(pool).inc(p["energy_wh"])
                    metrics.CO2.labels(pool).inc(p["co2_g"])
                if p := news.get("price"):
                    pool = news["pool"]
                    metrics.COST.labels(pool, "kept" if news["counted"] else "wasted").inc(p["cost_usd"])
                    metrics.ON_DEMAND_COST.labels(pool).inc(p["on_demand_usd"])
                    metrics.ENERGY.labels(pool).inc(p["energy_wh"])
                    metrics.CO2.labels(pool).inc(p["co2_g"])
                if sent := parse_ts(ev.get("ts")):
                    metrics.EVENT_LAG.observe((datetime.now(timezone.utc) - sent).total_seconds())
            except Exception:
                log.exception("could not apply event; it will be redelivered")
                await msg.nak(delay=5)
