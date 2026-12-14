"""Render one frame and upload the result. Shared by the CLI and the queue worker."""

import json
import os
from pathlib import Path

from boto3.s3.transfer import TransferConfig

from . import blender, storage
from .log import now
from .tracing import tracer

SCENE_CACHE = Path(os.environ.get("SCENE_CACHE", "/tmp/scenes"))
# No transfer thread pool: our files are ~1 MB, and boto3's pool threads lose the
# trace context, so their S3 spans would drop out of the trace.
NO_THREADS = TransferConfig(use_threads=False)


def fetch_scene(s3, key: str) -> Path:
    """Download a scene once per worker; later frames of the same job reuse it."""
    path = SCENE_CACHE / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        s3.download_file(storage.SCENES_BUCKET, key, str(tmp), Config=NO_THREADS)
        tmp.rename(path)
    return path


def render_and_upload(s3, job_id: str, scene_key: str, frame: int, work_dir: Path,
                      samples: int | None = None, attempt: int = 1) -> dict:
    with tracer.start_as_current_span("scene.fetch", attributes={"scene": scene_key}):
        scene = fetch_scene(s3, scene_key)
    started = now()
    with tracer.start_as_current_span("blender.render", attributes={
        "frame": frame, "samples": samples or 0, "threads": blender.threads()}) as span:
        png, result = blender.render_frame(scene, work_dir, frame, samples)
        span.set_attribute("cpu_seconds", result.cpu_seconds or 0)
    prefix = f"jobs/{job_id}"
    record = {
        "job_id": job_id,
        "frame": frame,
        "scene": scene_key,
        "samples": samples,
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
    with tracer.start_as_current_span("s3.upload"):
        s3.upload_file(str(png), storage.FRAMES_BUCKET, f"{prefix}/{png.name}",
                       ExtraArgs={"ContentType": "image/png"}, Config=NO_THREADS)
        s3.put_object(Bucket=storage.FRAMES_BUCKET, Key=f"{prefix}/{png.stem}.json",
                      Body=json.dumps(record, indent=2).encode(), ContentType="application/json")
    png.unlink()
    return record
