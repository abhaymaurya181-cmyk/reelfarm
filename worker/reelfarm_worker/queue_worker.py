"""Long-running worker: pull frames from JetStream, render, report, ack.

Fault tolerance comes from JetStream acks:
- a frame is only removed from the queue when we ack it, after the upload;
- while Blender runs we send "in progress" every 10 s, so ack_wait (30 s) never
  expires on a slow frame;
- if this pod dies, the heartbeats stop and the frame is redelivered to another
  worker after at most 30 s.

Gentle stop (Phase 3): on SIGTERM (KEDA scaling down, or a spot node being
reclaimed) the worker stops fetching, finishes the frame it has, acks it and
exits. Kubernetes waits `terminationGracePeriodSeconds` for this.
"""

import asyncio
import json
import os
import signal
import tempfile
from pathlib import Path

import nats
from nats.errors import TimeoutError as NatsTimeout

from opentelemetry.trace import SpanKind, Status, StatusCode

from . import blender, metrics, node_info, storage, tracing
from .tracing import tracer
from .log import event, now
from .render import render_and_upload

NATS_URL = os.environ.get("NATS_URL", "nats://nats:4222")
FRAMES_STREAM, FRAMES_SUBJECT, CONSUMER = "FRAMES", "render.frames", "workers"
HEARTBEAT_SECONDS = 10
MAX_DELIVER = 5  # must match the consumer config set by the API
NODE: dict = {}  # pool, machine type, region, requests: sent with every event for pricing


async def heartbeat(msg) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        await msg.in_progress()


async def publish_event(js, ev: dict) -> None:
    ev = {"ts": now(), "node": os.environ.get("NODE_NAME"), "pod": os.environ.get("POD_NAME"),
          **NODE, **ev}
    # headers carry the current span, so the API's event.record joins this trace
    await js.publish(f"render.events.{ev['job_id']}", json.dumps(ev).encode(), headers=tracing.inject())
    event(f"frame_{ev['type']}", **ev)


async def sample_sharing(js, counts: list[int]) -> None:
    """Every 3 s while a frame renders: how many frames compete for our CPU.

    A feature for the render-time model (ADR 0011). JetStream's "ack pending"
    is the number of frames delivered and not finished yet, i.e. rendering now,
    across the cluster: exactly what competes when all nodes share one machine
    (kind). With CPU_SHARING_SCOPE=node (GKE) it is capped by the worker pods on
    our own node. Running pods alone over-count: KEDA keeps idle pods for 60 s.
    """
    node_scope = os.environ.get("CPU_SHARING_SCOPE", "node") == "node"
    while True:
        try:
            n = (await js.consumer_info(FRAMES_STREAM, CONSUMER)).num_ack_pending
            if node_scope:
                on_node = await asyncio.to_thread(node_info.workers_on_node)
                n = min(n, on_node) if on_node is not None else n
            counts.append(n)
        except Exception as e:  # a missed sample is fine; a missed frame is not
            event("sharing_sample_failed", error=str(e)[:200])
        await asyncio.sleep(3)


async def handle(js, store, msg) -> None:
    task = json.loads(msg.data)
    attempt = msg.metadata.num_delivered
    base = {"job_id": task["job_id"], "frame": task["frame"], "attempt": attempt}
    attrs = {"job.id": task["job_id"], "frame": task["frame"], "attempt": attempt}
    parent = tracing.extract(msg.headers)  # the API's nats.publish span for this frame

    # Time spent in the queue, as a span that starts when the frame entered the stream.
    if attempt == 1 and msg.metadata.timestamp:
        tracer.start_span("queue.wait", context=parent, attributes=attrs,
                          start_time=int(msg.metadata.timestamp.timestamp() * 1e9)).end()

    # A short span sent at once: if this worker is killed mid-render, the trace
    # still shows that this attempt started (and the retry next to it).
    with tracer.start_as_current_span("frame.started", context=parent, kind=SpanKind.CONSUMER,
                                      attributes=attrs):
        await publish_event(js, {"type": "started", **base})
    await asyncio.to_thread(tracing.flush)

    with tracer.start_as_current_span("frame.render", context=parent, attributes=attrs) as span:
        beat = asyncio.create_task(heartbeat(msg))
        sharing: list[int] = []
        sampler = asyncio.create_task(sample_sharing(js, sharing))
        metrics.BUSY.set(1)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                # to_thread copies contextvars, so spans inside stay in this trace
                record = await asyncio.to_thread(
                    render_and_upload, store, task["job_id"], task["scene_key"], task["frame"],
                    Path(tmp), task.get("samples"), attempt, task.get("resolution_pct"),
                )
        except Exception as e:  # Blender error, missing scene, S3 error...
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)[:200]))
            final = attempt >= MAX_DELIVER
            await publish_event(js, {"type": "failed", "final": final, "error": str(e)[-2000:], **base})
            metrics.FRAMES.labels("failed").inc()
            if final:
                await msg.term()            # give up: never redeliver
            else:
                await msg.nak(delay=5 * attempt)  # retry later, maybe on another worker
            return
        finally:
            beat.cancel()
            sampler.cancel()
            metrics.BUSY.set(0)

        await publish_event(js, {"type": "done", **base, **{k: record[k] for k in (
            "wall_seconds", "cpu_seconds", "output_key", "threads")},
            "sharing_workers": round(sum(sharing) / len(sharing), 2) if sharing else None})
        await msg.ack()  # only now does the frame leave the queue
        metrics.FRAMES.labels("done").inc()
        tid = tracing.trace_id()
        # exemplar: a dot on the render-time chart that links to this trace
        metrics.RENDER_SECONDS.observe(record["wall_seconds"], exemplar={"trace_id": tid} if tid else None)
        metrics.CPU_SECONDS.inc(record["cpu_seconds"] or 0)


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

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: (event("stop_requested", signal=s.name), stop.set()))

    tracing.setup()
    NODE.update(node_info.lookup())
    store = storage.client()
    metrics.serve()
    event("worker_ready", blender=blender.version(), threads=blender.threads())
    done = 0
    while not stop.is_set():
        try:
            msgs = await sub.fetch(1, timeout=5)
        except (NatsTimeout, TimeoutError):
            continue  # queue empty; KEDA scales us to zero after the cooldown
        for msg in msgs:
            if stop.is_set():
                await msg.nak()  # fetched just as we were told to stop: hand it back now
                continue
            await handle(js, store, msg)  # never cut short: finish, upload, ack
            done += 1

    # Events were confirmed by JetStream (js.publish waits for the reply); flush
    # sends the last ack. Not drain(): it waits ~30 s on the pull subscription.
    await nc.flush()
    await nc.close()
    tracing.shutdown()  # send the last spans
    event("worker_stopped", frames_done=done)
