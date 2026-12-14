"""Run Blender as a child process and measure it."""

import os
import resource
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

SCENES_DIR = Path(__file__).resolve().parent.parent / "scenes"


@dataclass
class RunResult:
    wall_seconds: float
    cpu_seconds: float  # user + system CPU time of Blender itself
    output_tail: str


class BlenderError(RuntimeError):
    pass


def threads() -> int:
    # Set from the pod's CPU limit (downward API). Without it Blender sees every
    # host core, starts too many threads and gets throttled.
    return int(os.environ.get("BLENDER_THREADS") or os.cpu_count() or 1)


def version() -> str:
    out = subprocess.run(["blender", "--version"], capture_output=True, text=True, check=True)
    return out.stdout.splitlines()[0].strip()


def run(args: list[str]) -> RunResult:
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.monotonic()
    proc = subprocess.run(["blender", "-b", "--factory-startup", *args], capture_output=True, text=True)
    wall = time.monotonic() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = (after.ru_utime - before.ru_utime) + (after.ru_stime - before.ru_stime)
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-15:])
    if proc.returncode != 0:
        raise BlenderError(f"blender exited {proc.returncode}:\n{tail}")
    return RunResult(round(wall, 3), round(cpu, 3), tail)


def make_scene(out: Path, complexity: int, seed: int, frames: int, samples: int) -> RunResult:
    return run([
        "--python", str(SCENES_DIR / "generate.py"), "--",
        "--complexity", str(complexity), "--seed", str(seed),
        "--frames", str(frames), "--samples", str(samples), "--out", str(out),
    ])


def render_frame(scene: Path, out_dir: Path, frame: int, samples: int | None = None,
                 resolution_pct: int | None = None) -> tuple[Path, RunResult]:
    # Order matters on Blender's command line: the file loads first, then the
    # Python override and output settings, and -f last.
    settings = []
    if samples:
        settings.append(f"s.cycles.samples = {int(samples)}")
    if resolution_pct:
        settings.append(f"s.render.resolution_percentage = {int(resolution_pct)}")
    overrides = []
    if settings:
        overrides = ["--python-expr", "import bpy; s = bpy.context.scene; " + "; ".join(settings)]
    result = run([
        str(scene),
        *overrides,
        "--render-output", str(out_dir / "frame_####"),
        "--render-format", "PNG",
        "--threads", str(threads()),
        "--render-frame", str(frame),
    ])
    png = out_dir / f"frame_{frame:04d}.png"
    if not png.exists():
        raise BlenderError(f"blender finished but {png.name} is missing:\n{result.output_tail}")
    return png, result
