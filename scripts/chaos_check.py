"""Check one chaos job. Used by chaos.sh; prints one JSON line with the verdict.

  python3 scripts/chaos_check.py <expect: done|failed> <job.json> <attempts.json> <png_count>

PASS for an "done" job means:
  - every frame is done and has exactly one PNG in S3 (exactly-once result);
  - every frame has exactly one counted attempt;
  - no worker ran on the on-demand node.
PASS for a "failed" job (poison frame) means every frame failed after max attempts.

Wasted render seconds = work whose result we threw away:
  - a duplicate "done" (rendered twice): its wall seconds;
  - a failed attempt: started -> finished;
  - an attempt that never finished (worker or node died): an estimate, since we
    never hear from a dead worker. Started -> the next attempt's start, minus
    the 30 s ack wait, but never more than the frame's successful render (it
    would have finished by then; the rest was queue wait, not work).
"""

import json
import sys
from collections import defaultdict
from datetime import datetime

ACK_WAIT = 30
MAX_DELIVER = 5
ON_DEMAND_NODE = "reelfarm-worker"


def ts(v):
    return datetime.fromisoformat(v) if v else None


def main() -> None:
    expect, job_path, att_path, pngs = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    job = json.load(open(job_path))
    attempts = json.load(open(att_path))
    frames = job["frames"]
    total = job["progress"]["total"]
    problems = []

    by_frame = defaultdict(list)
    for a in attempts:
        by_frame[a["frame"]].append(a)

    if job["status"] != expect:
        problems.append(f"job is {job['status']}, expected {expect}")
    if expect == "done":
        not_done = [f["frame"] for f in frames if f["status"] != "done"]
        if not_done:
            problems.append(f"frames not done: {not_done}")
        if pngs != total:
            problems.append(f"{pngs} PNGs in S3 for {total} frames")
        bad = [n for n in range(job["frame_start"], job["frame_end"] + 1)
               if sum(a["counted"] for a in by_frame[n]) != 1]
        if bad:
            problems.append(f"frames without exactly one counted attempt: {bad}")
    else:
        short = [f["frame"] for f in frames if f["status"] != "failed" or f["attempts"] < MAX_DELIVER]
        if short:
            problems.append(f"frames not failed after {MAX_DELIVER} attempts: {short}")
        if pngs:
            problems.append(f"{pngs} PNGs in S3 for a failed job")

    on_demand = sorted({a["pod"] for a in attempts if a["node"] == ON_DEMAND_NODE})
    if on_demand:
        problems.append(f"workers ran on the on-demand node: {on_demand}")

    wasted = 0.0
    for tries in by_frame.values():
        tries.sort(key=lambda a: a["attempt"])
        for i, a in enumerate(tries):
            if a["counted"]:
                continue
            if a["status"] == "done":
                wasted += a["wall_seconds"] or 0
            elif a["status"] == "failed" and a["started_at"] and a["finished_at"]:
                wasted += (ts(a["finished_at"]) - ts(a["started_at"])).total_seconds()
            elif a["status"] == "started" and a["started_at"] and i + 1 < len(tries) and tries[i + 1]["started_at"]:
                gap = (ts(tries[i + 1]["started_at"]) - ts(a["started_at"])).total_seconds()
                full = next((t["wall_seconds"] for t in tries if t["counted"] and t["wall_seconds"]), gap)
                wasted += min(max(0.0, gap - ACK_WAIT), full)

    print(json.dumps({
        "result": "FAIL" if problems else "PASS",
        "frames": total,
        "pngs": pngs,
        "attempts": len(attempts),
        "extra_attempts": len(attempts) - len(by_frame),
        "wasted_s": round(wasted, 1),
        "nodes": sorted({a["node"] for a in attempts if a["node"]}),
        "problems": problems,
    }))


if __name__ == "__main__":
    main()
