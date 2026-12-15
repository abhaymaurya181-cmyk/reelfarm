"""ML-1: export the training table for the render-time model.

  python3 scripts/dataset.py     # -> ml/data/renders.csv + a summary

One row per frame that was kept (the counted attempt): what we knew before
rendering (scene features, samples, frame, CPU sharing) and what it took
(wall seconds, the target; CPU seconds). Only jobs with scene features and
attempts with a sharing count are used, i.e. data from ML-1 onwards.
"""

import csv
import hashlib
import io
import json
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ml/data/renders.csv"
sys.path.insert(0, str(ROOT / "ml"))
from reelfarm_ml.data import QUERY, flatten  # noqa: E402  (stdlib only)


def fetch() -> list[dict]:
    sql = f"\\copy ({' '.join(QUERY.split())}) to stdout with csv header"
    out = subprocess.run(["kubectl", "-n", "reelfarm", "exec", "reelfarm-db-1", "-c", "postgres", "--",
                          "psql", "-U", "postgres", "-d", "app", "-c", sql],
                         check=True, capture_output=True, text=True).stdout
    rows = [flatten(r) for r in csv.DictReader(io.StringIO(out))]
    return rows


def summary(rows: list[dict]) -> None:
    print(f"{len(rows)} frames from {len({r['job_id'] for r in rows})} jobs, "
          f"{len({r['scene_key'] for r in rows})} scenes")
    full = [r for r in rows if int(r["resolution_pct"]) == 100]
    cell = defaultdict(list)
    for r in full:
        cell[(int(r["scene_complexity"]), int(r["samples"]))].append(float(r["wall_seconds"]))
    samples = sorted({s for _, s in cell})
    print("\nmedian seconds per frame at 100% resolution (rows: complexity, columns: samples)")
    print("      " + "".join(f"{s:>8}" for s in samples))
    for c in sorted({c for c, _ in cell}):
        print(f"c{c:<5}" + "".join(
            f"{statistics.median(cell[(c, s)]):>8.1f}" if cell[(c, s)] else f"{'-':>8}" for s in samples))
    res = defaultdict(list)
    for r in rows:
        res[int(r["resolution_pct"])].append(float(r["wall_seconds"]) / int(r["samples"]))
    print("\nresolution -> median seconds per sample")
    for k in sorted(res):
        print(f"  {k:>3}% -> {len(res[k]):>4} frames, {statistics.median(res[k]):.3f} s/sample")
    share = defaultdict(list)
    for r in rows:
        share[round(float(r["sharing_workers"]))].append(float(r["wall_seconds"]) / int(r["samples"]))
    print("\nCPU sharing: workers -> frames, median seconds per sample")
    for k in sorted(share):
        print(f"  {k:>2} -> {len(share[k]):>4} frames, {statistics.median(share[k]):.3f} s/sample")


def main() -> int:
    rows = fetch()
    if not rows:
        print("No ML rows yet: run make sweep first.")
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()[:12]
    print(f"wrote {OUT.relative_to(ROOT)} (sha256 {digest})")
    summary(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
