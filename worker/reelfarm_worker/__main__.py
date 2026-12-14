"""ReelFarm worker CLI.

  python -m reelfarm_worker make-scene   --name demo-c3 --complexity 3
  python -m reelfarm_worker render-frame --scene demo-c3.blend --frame 1 --job-id demo
  python -m reelfarm_worker work         # queue consumer (the normal mode)
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import blender, storage
from .log import event
from .render import render_and_upload


def cmd_make_scene(a) -> None:
    store = storage.client()
    key = f"{a.name}.blend"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / key
        result = blender.make_scene(out, a.complexity, a.seed, a.frames, a.samples)
        feats = out.with_suffix(".json")  # written by generate.py
        # Features first: a scene that is listed always has them.
        store.upload(feats, storage.SCENES_BUCKET, f"{a.name}.json", "application/json")
        store.upload(out, storage.SCENES_BUCKET, key, "application/octet-stream")
        features = json.loads(feats.read_text())
    event("scene_created", bucket=storage.SCENES_BUCKET, key=key, wall_seconds=result.wall_seconds,
          **features)


def cmd_render_frame(a) -> None:
    store = storage.client()
    event("frame_started", job_id=a.job_id, frame=a.frame, scene=a.scene)
    with tempfile.TemporaryDirectory() as tmp:
        record = render_and_upload(store, a.job_id, a.scene, a.frame, Path(tmp), a.samples)
    event("frame_done", key=record["output_key"], **record)


def cmd_work(a) -> None:
    import asyncio

    from .queue_worker import run
    asyncio.run(run())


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
    r.add_argument("--samples", type=int)
    r.set_defaults(fn=cmd_render_frame)

    w = sub.add_parser("work", help="pull frames from the queue and render them, forever")
    w.set_defaults(fn=cmd_work)

    a = p.parse_args()
    try:
        a.fn(a)
    except blender.BlenderError as e:
        event("failed", cmd=a.cmd, error=str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
