"""Training rows and model features for the render-time model (ADR 0011).

Standard library only: scripts/dataset.py imports it on the host, the training
Job and the predictor import it in the ml image. One place turns "a frame and
its job" into model inputs, so training and serving can't drift apart.
"""

import json
import zlib

# One row per frame that was kept (the counted attempt), from ML-1 onwards.
QUERY = """
select a.job_id, a.frame, j.scene_key, j.samples, j.resolution_pct, j.scene_features::text as features,
       a.sharing_workers, a.wall_seconds, a.cpu_seconds, a.node, a.pool, a.instance_type,
       a.cpu_request, a.started_at
from attempts a join jobs j on j.id = a.job_id
where a.status = 'done' and a.counted
  and jsonb_typeof(j.scene_features) = 'object' and a.sharing_workers is not null
order by a.started_at
"""

# Facts from <scene>.json (worker/scenes/generate.py), copied as scene_<name>.
SCENE_FEATURES = ["complexity", "seed", "objects", "triangles", "vertices", "mesh_detail", "lights",
                  "materials", "metallic_materials", "resolution_x", "resolution_y", "frames"]

# What the model sees: all known before rendering. Not the generator's own
# knobs (complexity, seed, mesh_detail): a real scene has no such labels.
MODEL_FEATURES = ["samples", "resolution_pct", "pixels", "work", "sharing_workers", "orbit",
                  "scene_objects", "scene_triangles", "scene_vertices", "scene_lights",
                  "scene_materials", "scene_metallic_materials"]
TARGET = "wall_seconds"


def model_inputs(scene: dict, samples: int, resolution_pct: int, frame: int,
                 sharing_workers: float) -> dict:
    """The model's input row for one frame. Used for training and for serving."""
    pct = int(resolution_pct) / 100
    pixels = round(int(scene["resolution_x"]) * pct) * round(int(scene["resolution_y"]) * pct)
    return {
        "samples": int(samples),
        "resolution_pct": int(resolution_pct),
        "pixels": pixels,
        # Cycles' work is roughly samples x pixels: trees can't multiply, so we do.
        "work": int(samples) * pixels / 1e6,
        "sharing_workers": float(sharing_workers),
        # Where in the camera orbit this frame is (0..1): views differ in cost.
        "orbit": round((int(frame) - 1) / max(int(scene.get("frames", 100)) - 1, 1), 4),
        **{f"scene_{k}": scene.get(k) for k in SCENE_FEATURES},
    }


def flatten(row: dict) -> dict:
    """A QUERY row (scene features as JSON text) -> one flat training row."""
    r = dict(row)
    scene = json.loads(r.pop("features"))
    r.update(model_inputs(scene, r["samples"], r["resolution_pct"], r["frame"], r["sharing_workers"]))
    return r


def is_test_scene(scene_key: str) -> bool:
    """Held-out scenes for the promotion gate: a stable hash, so the same scenes
    stay held out as data grows, and every model is judged on scenes it never saw."""
    return zlib.crc32(scene_key.encode()) % 4 == 0
