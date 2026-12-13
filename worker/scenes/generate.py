"""Build a ReelFarm sample scene. Runs inside Blender, not plain Python:

    blender -b --factory-startup -P generate.py -- --complexity 3 --seed 1 --out scene.blend

`complexity` (1-10) controls how heavy the scene is to render:
object count grows with complexity squared, mesh detail grows with it too.
The same complexity + seed always gives the same scene.
"""

import argparse
import math
import random
import sys

import bpy


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--complexity", type=int, default=3, choices=range(1, 11))
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--frames", type=int, default=100)
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--out", required=True)
    return p.parse_args(argv)


def node_tree_of(datablock):
    # Blender 5 always uses nodes; older versions need use_nodes switched on.
    if datablock.node_tree is None:
        datablock.use_nodes = True
    return datablock.node_tree


def make_material(name, color, metallic, roughness):
    mat = bpy.data.materials.new(name)
    bsdf = node_tree_of(mat).nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


def add_shape(kind, detail, location, scale):
    if kind == "sphere":
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=detail, location=location)
    elif kind == "torus":
        bpy.ops.mesh.primitive_torus_add(
            major_segments=12 * detail, minor_segments=6 * detail, location=location
        )
    elif kind == "cylinder":
        bpy.ops.mesh.primitive_cylinder_add(vertices=8 * detail, location=location)
    else:
        bpy.ops.mesh.primitive_cube_add(location=location)
    obj = bpy.context.active_object
    obj.scale = (scale, scale, scale)
    if kind in ("sphere", "torus"):
        bpy.ops.object.shade_smooth()
    return obj


def build(args):
    rng = random.Random(args.seed)
    scene = bpy.context.scene

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    # Ground
    bpy.ops.mesh.primitive_plane_add(size=60)
    bpy.context.active_object.data.materials.append(
        make_material("ground", (0.08, 0.08, 0.09), 0.0, 0.8)
    )

    # Objects on a jittered grid
    palette = [(0.9, 0.3, 0.2), (0.2, 0.5, 0.9), (0.95, 0.75, 0.2), (0.3, 0.8, 0.5), (0.85, 0.85, 0.85)]
    materials = [
        make_material(f"m{i}", c, metallic=rng.choice([0.0, 0.0, 1.0]), roughness=rng.uniform(0.1, 0.7))
        for i, c in enumerate(palette)
    ]
    side = 2 * args.complexity
    detail = min(1 + args.complexity // 2, 6)
    spacing = 2.4
    for ix in range(side):
        for iy in range(side):
            x = (ix - side / 2 + 0.5) * spacing + rng.uniform(-0.5, 0.5)
            y = (iy - side / 2 + 0.5) * spacing + rng.uniform(-0.5, 0.5)
            scale = rng.uniform(0.4, 1.0)
            kind = rng.choice(["sphere", "cube", "torus", "cylinder"])
            obj = add_shape(kind, detail, (x, y, scale), scale)
            obj.data.materials.append(rng.choice(materials))

    # Lights
    bpy.ops.object.light_add(type="SUN", rotation=(math.radians(50), 0, math.radians(30)))
    bpy.context.active_object.data.energy = 3.0
    bpy.ops.object.light_add(type="AREA", location=(0, 0, 12))
    bpy.context.active_object.data.energy = 800.0
    bpy.context.active_object.data.size = 8.0

    world = bpy.data.worlds.new("world")
    scene.world = world
    node_tree_of(world).nodes["Background"].inputs["Color"].default_value = (0.05, 0.06, 0.09, 1.0)

    # Camera orbits the scene once over the frame range, always looking at the centre
    radius = side * spacing * 0.9 + 6
    bpy.ops.object.empty_add(location=(0, 0, 0))
    pivot = bpy.context.active_object
    bpy.ops.object.camera_add(location=(radius, 0, radius * 0.55))
    cam = bpy.context.active_object
    cam.parent = pivot
    look = cam.constraints.new("TRACK_TO")
    look.target = pivot
    scene.camera = cam
    pivot.rotation_euler = (0, 0, 0)
    pivot.keyframe_insert("rotation_euler", frame=1)
    pivot.rotation_euler = (0, 0, 2 * math.pi)
    pivot.keyframe_insert("rotation_euler", frame=args.frames)

    # Render settings: Cycles on CPU, small and fast
    scene.frame_start, scene.frame_end = 1, args.frames
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y = 640, 360
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    # Record what we built, for the render-time predictor later
    scene["reelfarm_complexity"] = args.complexity
    scene["reelfarm_seed"] = args.seed
    scene["reelfarm_objects"] = side * side

    bpy.ops.wm.save_as_mainfile(filepath=args.out, compress=True)
    print(f"REELFARM_SCENE objects={side * side} detail={detail} out={args.out}")


if __name__ == "__main__":
    build(parse_args())
