"""ML-1: render a varied set of frames through the normal farm, for training data.

  python3 scripts/sweep.py --plan        # print the plan, change nothing
  python3 scripts/sweep.py               # make missing scenes, then render

What varies, and why:
  scene complexity 1..N, several seeds  -> objects and triangles (scene features)
  samples                               -> Cycles work per pixel
  resolution (25/50/100%)               -> pixels (16x range)
  frame window                          -> the camera orbits, so views differ
  wave size (jobs submitted together)   -> how many workers share the CPU
Each job is an ordinary job: rows land in Postgres like any other, with the
scene's features frozen on the job and CPU sharing on every attempt.
The same --seed gives the same plan.

Needs: kubectl (current context), the API reachable (it port-forwards itself).
"""

import argparse
import json
import random
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NS = "reelfarm"
PORT = 18003
API = f"http://localhost:{PORT}"


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def scene_name(c: int, seed: int) -> str:
    return f"sweep-c{c}-s{seed}"


def make_scenes(names: list[tuple[str, int, int]]) -> None:
    """One make-scene Job per missing scene (same manifest as the demo scene)."""
    template = (ROOT / "infra/k8s/jobs/make-scene.yaml").read_text()
    for name, c, seed in names:
        doc = template.replace("name: make-scene", f"name: make-scene-{name}").replace(
            'args: [make-scene, --name, demo-c3, --complexity, "3", --seed, "1", --frames, "100"]',
            f'args: [make-scene, --name, {name}, --complexity, "{c}", --seed, "{seed}", --frames, "100"]')
        assert f"--name, {name}" in doc, "make-scene.yaml args changed; update sweep.py"
        subprocess.run(["kubectl", "-n", NS, "delete", "job", f"make-scene-{name}", "--ignore-not-found"],
                       check=True, capture_output=True)
        subprocess.run(["kubectl", "apply", "-f", "-"], input=doc.encode(), check=True, capture_output=True)
        print(f"  making {name} (complexity {c}, seed {seed})")
    for name, _, _ in names:
        subprocess.run(["kubectl", "-n", NS, "wait", "--for=condition=complete", f"job/make-scene-{name}",
                        "--timeout=600s"], check=True, capture_output=True)
        print(f"  {name} ready")


def plan(a) -> list[list[dict]]:
    """Jobs grouped into waves. Each job: scene, a frame window, samples."""
    rng = random.Random(a.seed)
    jobs = []
    for c in range(1, a.max_complexity + 1):
        for seed in range(1, a.seeds + 1):
            for samples in a.samples:
                for res in a.resolutions:
                    start = rng.randint(1, 100 - a.frames + 1)
                    jobs.append({"scene": scene_name(c, seed) + ".blend", "frame_start": start,
                                 "frame_end": start + a.frames - 1, "samples": samples,
                                 "resolution_pct": res})
    rng.shuffle(jobs)
    waves, i = [], 0
    while i < len(jobs):
        size = rng.choice(a.wave_sizes)
        waves.append(jobs[i:i + size])
        i += size
    return waves


def wait_done(ids: list[str], timeout: int) -> None:
    end = time.time() + timeout
    while time.time() < end:
        states = [call("GET", f"/jobs/{i}")["status"] for i in ids]
        if all(s in ("done", "failed") for s in states):
            if "failed" in states:
                print(f"  warning: {states.count('failed')} job(s) failed")
            return
        time.sleep(5)
    raise TimeoutError(f"jobs not finished after {timeout}s: {ids}")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--plan", action="store_true", help="print the plan only")
    p.add_argument("--max-complexity", type=int, default=10)
    p.add_argument("--seeds", type=int, default=2, help="scenes per complexity")
    p.add_argument("--samples", type=int, nargs="+", default=[8, 16, 32, 64])
    p.add_argument("--resolutions", type=int, nargs="+", default=[25, 50, 100], help="percent")
    p.add_argument("--frames", type=int, default=3, help="frames per job")
    p.add_argument("--wave-sizes", type=int, nargs="+", default=[1, 2, 4, 8, 12])
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()

    waves = plan(a)
    n_jobs = sum(len(w) for w in waves)
    print(f"{a.max_complexity * a.seeds} scenes, {n_jobs} jobs, {n_jobs * a.frames} frames, "
          f"{len(waves)} waves (sizes {[len(w) for w in waves]})")
    if a.plan:
        for i, w in enumerate(waves, 1):
            print(f"wave {i}: " + ", ".join(
                f"{j['scene']} s{j['samples']} r{j['resolution_pct']} f{j['frame_start']}" for j in w))
        return 0

    pf = subprocess.Popen(["kubectl", "-n", NS, "port-forward", "svc/api", f"{PORT}:8000"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                call("GET", "/healthz")
                break
            except Exception:
                time.sleep(0.5)
        have = {s["key"] for s in call("GET", "/scenes") if s.get("features")}
        missing = [(scene_name(c, s), c, s) for c in range(1, a.max_complexity + 1)
                   for s in range(1, a.seeds + 1) if scene_name(c, s) + ".blend" not in have]
        if missing:
            print(f"Making {len(missing)} scenes")
            make_scenes(missing)

        t0 = time.time()
        for i, wave in enumerate(waves, 1):
            ids = [call("POST", "/jobs", j)["id"] for j in wave]
            wait_done(ids, timeout=3600)
            print(f"wave {i}/{len(waves)} done ({len(wave)} jobs), {round(time.time() - t0)}s so far", flush=True)
    finally:
        pf.terminate()
    print("Sweep done. Next: make dataset")
    return 0


if __name__ == "__main__":
    sys.exit(main())
