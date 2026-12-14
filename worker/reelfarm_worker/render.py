"""Render one frame and upload the result. Shared by the CLI and the queue worker."""

import json
import os
from pathlib import Path

from . import blender, storage
from .log import now

SCENE_CACHE = Path(os.environ.get("SCENE_CACHE", "/tmp/scenes"))


def fetch_scene(s3, key: str) -> Path:
    """Download a scene once per worker; later frames of the same job reuse it."""
    path = SCENE_CACHE / key
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        s3.download_file(storage.SCENES_BUCKET, key, str(tmp))
        tmp.rename(path)
    return path


def render_and_upload(s3, job_id: str, scene_key: str, frame: int, work_dir: Path,
                      samples: int | None = None, attempt: int = 1) -> dict:
    scene = fetch_scene(s3, scene_key)
    started = now()
    png, result = blender.render_frame(scene, work_dir, frame, samples)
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
    s3.upload_file(str(png), storage.FRAMES_BUCKET, f"{prefix}/{png.name}",
                   ExtraArgs={"ContentType": "image/png"})
    s3.put_object(Bucket=storage.FRAMES_BUCKET, Key=f"{prefix}/{png.stem}.json",
                  Body=json.dumps(record, indent=2).encode(), ContentType="application/json")
    png.unlink()
    return record
