#!/usr/bin/env bash
# Phase 2 demo: submit a job to the API and watch it until every frame is done.
#   ./scripts/submit-job.sh [frames] [scene] [samples]
set -euo pipefail
FRAMES=${1:-20}; SCENE=${2:-demo-c3.blend}; SAMPLES=${3:-16}
NS=reelfarm; PORT=18000

kubectl -n "$NS" port-forward svc/api "$PORT:8000" >/dev/null 2>&1 &
PF=$!; trap 'kill $PF 2>/dev/null' EXIT
for _ in $(seq 1 20); do curl -sf "localhost:$PORT/healthz" >/dev/null && break; sleep 0.5; done

JOB=$(curl -sf -X POST "localhost:$PORT/jobs" -H 'content-type: application/json' \
  -d "{\"scene\":\"$SCENE\",\"frame_start\":1,\"frame_end\":$FRAMES,\"samples\":$SAMPLES}" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
echo "Submitted job $JOB ($FRAMES frames of $SCENE)"

START=$(date +%s)
while true; do
  OUT=$(curl -sf "localhost:$PORT/jobs/$JOB")
  LINE=$(python3 -c 'import sys,json; j=json.load(sys.stdin); p=j["progress"]; print(j["status"], p["done"], p["rendering"], p["queued"], p["failed"], p["total"])' <<<"$OUT")
  read -r STATUS DONE RENDERING QUEUED FAILED TOTAL <<<"$LINE"
  printf "\r[%3ss] %-8s done %3s/%s  rendering %s  queued %s  failed %s " \
    $(( $(date +%s) - START )) "$STATUS" "$DONE" "$TOTAL" "$RENDERING" "$QUEUED" "$FAILED"
  [[ "$STATUS" == done || "$STATUS" == failed ]] && break
  sleep 2
done
echo
python3 - "$OUT" <<'PY'
import json, sys, collections
j = json.loads(sys.argv[1])
by_node = collections.Counter(f["node"] for f in j["frames"])
wall = [f["wall_seconds"] for f in j["frames"] if f["wall_seconds"]]
print(f"Frames per node: {dict(by_node)}")
if wall:
    print(f"Render time per frame: avg {sum(wall)/len(wall):.1f}s, max {max(wall):.1f}s")
retried = [f["frame"] for f in j["frames"] if f["attempts"] > 1]
print(f"Frames that needed a retry: {retried or 'none'}")
PY
