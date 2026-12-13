"""ReelFarm worker CLI.

  python -m reelfarm_worker make-scene   --name demo-c3 --complexity 3
  python -m reelfarm_worker render-frame --scene demo-c3.blend --frame 1 --job-id demo
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from . import blender, storage
from .log import event, now


def cmd_make_scene(a) -> None:
    s3 = storage.client()
    key = f"{a.name}.blend"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / key
        result = blender.make_scene(out, a.complexity, a.seed, a.frames, a.samples)
        s3.upload_file(str(out), storage.SCENES_BUCKET, key)
    event("scene_created", bucket=storage.SCENES_BUCKET, key=key, complexity=a.complexity,
          seed=a.seed, frames=a.frames, wall_seconds=result.wall_seconds)


def cmd_render_frame(a) -> None:
    s3 = storage.client()
    prefix = f"jobs/{a.job_id}"
    started = now()
    event("frame_started", job_id=a.job_id, frame=a.frame, scene=a.scene)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        scene = tmp / "scene.blend"
        s3.download_file(storage.SCENES_BUCKET, a.scene, str(scene))
        png, result = blender.render_frame(scene, tmp, a.frame)
        record = {
            "job_id": a.job_id,
            "frame": a.frame,
            "scene": a.scene,
            "node": os.environ.get("NODE_NAME", "unknown"),
            "pod": os.environ.get("POD_NAME", "unknown"),
            "threads": blender.threads(),
            "blender": blender.version(),
            "wall_seconds": result.wall_seconds,
            "cpu_seconds": result.cpu_seconds,
            "started_at": started,
            "finished_at": now(),
        }
        s3.upload_file(str(png), storage.FRAMES_BUCKET, f"{prefix}/{png.name}",
                       ExtraArgs={"ContentType": "image/png"})
        s3.put_object(Bucket=storage.FRAMES_BUCKET, Key=f"{prefix}/{png.stem}.json",
                      Body=json.dumps(record, indent=2).encode(), ContentType="application/json")
    event("frame_done", key=f"{storage.FRAMES_BUCKET}/{prefix}/{png.name}", **record)


def main() -> int:
    p = argparse.ArgumentParser(prog="reelfarm_worker")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("make-scene", help="generate a sample scene and upload it")
    s.add_argument("--name", required=True)
    s.add_argument("--complexity", type=int, default=3)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--frames", type=int, default=100)
    s.add_argument("--samples", type=int, default=16)
    s.set_defaults(fn=cmd_make_scene)

    r = sub.add_parser("render-frame", help="render one frame and upload it")
    r.add_argument("--scene", required=True, help="object key in the scenes bucket")
    r.add_argument("--frame", type=int, required=True)
    r.add_argument("--job-id", required=True)
    r.set_defaults(fn=cmd_render_frame)

    a = p.parse_args()
    try:
        a.fn(a)
    except blender.BlenderError as e:
        event("failed", cmd=a.cmd, error=str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
