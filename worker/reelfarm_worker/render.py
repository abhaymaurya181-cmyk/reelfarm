"""Render one frame and upload the result. Shared by the CLI and the queue worker."""

import json
import os
from pathlib import Path

from . import blender, storage
from .log import now
from .tracing import tracer

SCENE_CACHE = Path(os.environ.get("SCENE_CACHE", "/tmp/scenes"))


def fetch_scene(store: storage.Store, key: str) -> Path:
    """Download a scene once per worker; later frames of the same job reuse it."""
    path = SCENE_CACHE / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        store.download(storage.SCENES_BUCKET, key, tmp)
        tmp.rename(path)
    return path


def render_and_upload(store: storage.Store, job_id: str, scene_key: str, frame: int, work_dir: Path,
                      samples: int | None = None, attempt: int = 1,
                      resolution_pct: int | None = None) -> dict:
    with tracer.start_as_current_span("scene.fetch", attributes={"scene": scene_key}):
        scene = fetch_scene(store, scene_key)
    started = now()
    with tracer.start_as_current_span("blender.render", attributes={
        "frame": frame, "samples": samples or 0, "resolution_pct": resolution_pct or 100,
        "threads": blender.threads()}) as span:
        png, result = blender.render_frame(scene, work_dir, frame, samples, resolution_pct)
        span.set_attribute("cpu_seconds", result.cpu_seconds or 0)
    prefix = f"jobs/{job_id}"
    record = {
        "job_id": job_id,
        "frame": frame,
        "scene": scene_key,
        "samples": samples,
        "resolution_pct": resolution_pct,
        "attempt": attempt,
        "node": os.environ.get("NODE_NAME", "unknown"),
        "pod": os.environ.get("POD_NAME", "unknown"),
        "threads": blender.threads(),
        "blender": blender.version(),
        "wall_seconds": result.wall_seconds,
        "cpu_seconds": result.cpu_seconds,
        "output_key": f"{storage.FRAMES_BUCKET}/{prefix}/{png.name}",
        "started_at": started,
        "finished_at": now(),
    }
    with tracer.start_as_current_span("storage.upload"):
        store.upload(png, storage.FRAMES_BUCKET, f"{prefix}/{png.name}", "image/png")
        store.put_bytes(storage.FRAMES_BUCKET, f"{prefix}/{png.stem}.json",
                        json.dumps(record, indent=2).encode(), "application/json")
    png.unlink()
    return record
