import json

from reelfarm_ml import data

SCENE = {"resolution_x": 640, "resolution_y": 360, "frames": 100, "objects": 9, "triangles": 5000,
         "vertices": 2600, "lights": 2, "materials": 6, "metallic_materials": 1, "complexity": 3,
         "seed": 1, "mesh_detail": 2}


def test_model_inputs_scale_pixels_and_work():
    r = data.model_inputs(SCENE, samples=16, resolution_pct=50, frame=1, sharing_workers=2)
    assert r["pixels"] == 320 * 180
    assert r["work"] == 16 * 320 * 180 / 1e6
    assert r["orbit"] == 0.0
    assert set(data.MODEL_FEATURES) <= set(r)


def test_last_frame_is_end_of_orbit():
    assert data.model_inputs(SCENE, 16, 100, 100, 1)["orbit"] == 1.0


def test_flatten_reads_features_json():
    row = {"frame": 50, "samples": 8, "resolution_pct": 100, "sharing_workers": 3.0,
           "wall_seconds": 9.5, "features": json.dumps(SCENE)}
    r = data.flatten(row)
    assert "features" not in r
    assert r["scene_triangles"] == 5000 and r["wall_seconds"] == 9.5


def test_test_scenes_are_stable():
    # The gate compares models on the same unseen scenes, run after run.
    held = [s for s in (f"sweep-c{c}-s{n}.blend" for c in range(1, 11) for n in (1, 2))
            if data.is_test_scene(s)]
    assert held == ["sweep-c1-s2.blend", "sweep-c3-s1.blend", "sweep-c4-s2.blend",
                    "sweep-c6-s1.blend", "sweep-c9-s2.blend"]
