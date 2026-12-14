"""Long-running worker: pull frames from JetStream, render, report, ack.

Fault tolerance comes from JetStream acks:
- a frame is only removed from the queue when we ack it, after the upload;
- while Blender runs we send "in progress" every 10 s, so ack_wait (30 s) never
  expires on a slow frame;
- if this pod dies, the heartbeats stop and the frame is redelivered to another
  worker after at most 30 s.
"""

import asyncio
import json
import os
import tempfile
from pathlib import Path

import nats
from nats.errors import TimeoutError as NatsTimeout

from . import blender, storage
from .log import event, now
from .render import render_and_upload

NATS_URL = os.environ.get("NATS_URL", "nats://nats:4222")
FRAMES_STREAM, FRAMES_SUBJECT, CONSUMER = "FRAMES", "render.frames", "workers"
HEARTBEAT_SECONDS = 10
MAX_DELIVER = 5  # must match the consumer config set by the API


async def heartbeat(msg) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        await msg.in_progress()


async def publish_event(js, ev: dict) -> None:
    ev = {"ts": now(), "node": os.environ.get("NODE_NAME"), "pod": os.environ.get("POD_NAME"), **ev}
    await js.publish(f"render.events.{ev['job_id']}", json.dumps(ev).encode())
    event(f"frame_{ev['type']}", **ev)


async def handle(js, s3, msg) -> None:
    task = json.loads(msg.data)
    attempt = msg.metadata.num_delivered
    base = {"job_id": task["job_id"], "frame": task["frame"], "attempt": attempt}
    await publish_event(js, {"type": "started", **base})

    beat = asyncio.create_task(heartbeat(msg))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            record = await asyncio.to_thread(
                render_and_upload, s3, task["job_id"], task["scene_key"], task["frame"],
                Path(tmp), task.get("samples"), attempt,
            )
    except Exception as e:  # Blender error, missing scene, S3 error...
        final = attempt >= MAX_DELIVER
        await publish_event(js, {"type": "failed", "final": final, "error": str(e)[-2000:], **base})
        if final:
            await msg.term()            # give up: never redeliver
        else:
            await msg.nak(delay=5 * attempt)  # retry later, maybe on another worker
        return
    finally:
        beat.cancel()

    await publish_event(js, {"type": "done", **base, **{k: record[k] for k in (
        "wall_seconds", "cpu_seconds", "output_key", "threads")}})
    await msg.ack()  # only now does the frame leave the queue


async def run() -> None:
    nc = await nats.connect(NATS_URL, name=os.environ.get("POD_NAME", "worker"),
                            max_reconnect_attempts=-1)
    js = nc.jetstream()
    # The API creates the stream and consumer; wait for them if we start first.
    while True:
        try:
            sub = await js.pull_subscribe(FRAMES_SUBJECT, durable=CONSUMER, stream=FRAMES_STREAM)
            break
        except Exception as e:
            event("waiting_for_stream", error=str(e))
            await asyncio.sleep(3)

    s3 = storage.client()
    event("worker_ready", blender=blender.version(), threads=blender.threads())
    while True:
        try:
            msgs = await sub.fetch(1, timeout=5)
        except (NatsTimeout, TimeoutError):
            continue  # queue empty: keep polling (Phase 3: KEDA scales us to zero instead)
        for msg in msgs:
            await handle(js, s3, msg)
