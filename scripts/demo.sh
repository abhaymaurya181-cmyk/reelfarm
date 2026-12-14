#!/usr/bin/env bash
# Phase 9: the whole story in one run (the plan's "definition of done").
#   1. workers start at zero
#   2. submit a 100-frame job; KEDA scales workers up from zero
#   3. at ~30 frames done, a spot node dies with no warning (worst case: a
#      preemption with notice drains cleanly and loses nothing; see make chaos)
#   4. every frame still finishes exactly once (same check as make chaos)
#   5. workers scale back to zero
#   6. what it cost, what spot saved, how much CO2
# Exits non-zero if any step fails, so the demo can't rot quietly.
#   ./scripts/demo.sh [frames]
#   DEMO_JOB=<id> ./scripts/demo.sh   # drive a job someone else submitted (the
#                                     # recorder submits it through the web UI)
set -uo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm; PORT=18000; API="http://localhost:$PORT"
SCENE=demo-c3.blend; SAMPLES=16
FRAMES=${1:-100}; KILL_AT=$(( FRAMES * 3 / 10 ))
TMP=$(mktemp -d)
RESULTS=()
source scripts/lib/farm.sh

workers() { kubectl -n "$NS" get deploy worker -o jsonpath='{.status.replicas}' 2>/dev/null || echo 0; }
SAMPLER=""; KILLED=""
cleanup() {
  [[ -n "$SAMPLER" ]] && kill "$SAMPLER" 2>/dev/null
  [[ -n "$PF" ]] && kill "$PF" 2>/dev/null
  [[ -n "$KILLED" ]] && restore_node "$KILLED" quiet
  [[ -d "$TMP" ]] && rm -r "$TMP"
}
trap cleanup EXIT
fail() { log "FAIL: $*"; exit 1; }

api_up || fail "API not reachable; run make deploy"

wait_zero() {  # wait_zero <timeout s>
  local end=$((SECONDS + $1))
  until [[ "$(workers)" =~ ^0?$ ]]; do (( SECONDS < end )) || return 1; sleep 3; done
}

if [[ -z "${DEMO_JOB:-}" ]]; then
  log "1/6 waiting for workers to be at zero"
  wait_zero 300 || fail "workers never reached 0"
  log "    workers: 0"
fi

# Sample the worker count every 2 s for the summary.
( while true; do echo "$SECONDS $(workers)" >> "$TMP/workers"; sleep 2; done ) &
SAMPLER=$!

T0=$SECONDS
if [[ -n "${DEMO_JOB:-}" ]]; then
  JOB=$DEMO_JOB
  FRAMES=$(progress "$JOB" total) || fail "job $JOB not found"; KILL_AT=$(( FRAMES * 3 / 10 ))
else
  JOB=$(submit "$FRAMES") || fail "submit"
fi
log "2/6 job $JOB: $FRAMES frames"
log "    UI: http://localhost:3001/jobs/$JOB  (make ui)"
wait_for "$JOB" done 1 300 || fail "no frame finished in 5 min"
log "    first frame done; workers now $(workers)"

wait_for "$JOB" done "$KILL_AT" 900 || fail "never reached $KILL_AT frames"
read -r POD NODE <<<"$(rendering_attempt "$JOB")"
[[ -n "$NODE" ]] || fail "no frame rendering when it was time to kill a node"
KILLED=$NODE
log "3/6 $KILL_AT frames done: spot node $NODE dies with no warning (docker kill)"
docker kill "$NODE" >/dev/null
log "    $NODE is gone mid-frame; its frames go back to the queue after the 30 s ack wait"

wait_finished "$JOB" 1800 || fail "job did not finish in 30 min"
log "4/6 job finished; checking every frame"
check demo "$JOB" done $((SECONDS - T0))
VERDICT=$(python3 -c 'import sys,json; print(json.loads(sys.argv[1].split("|",2)[2])["result"])' "${RESULTS[0]}")
restore_node "$NODE"; KILLED=""
log "    $NODE is back"

log "5/6 waiting for workers to scale back to zero (KEDA cooldown 60 s)"
T1=$SECONDS
wait_zero 600 || fail "workers never went back to 0"
ZERO=$((SECONDS - T1))
kill "$SAMPLER" 2>/dev/null; SAMPLER=""
PEAK=$(awk '{ if ($2 > m) m = $2 } END { print m + 0 }' "$TMP/workers")
log "    workers: 0 (${ZERO}s after the last frame); peak was $PEAK"

log "6/6 cost and carbon"
./scripts/cost.sh "$JOB" | tail -6

# Times from the job's own timestamps (database), not this script's clock: the
# job may have been submitted before this script started (record-demo.sh).
read -r FIRST TOOK RETRIED < <(python3 -c '
import json, sys
from datetime import datetime
j = json.load(open(sys.argv[1]))
t = lambda k: datetime.fromisoformat(j[k])
print(round((t("started_at") - t("created_at")).total_seconds()),
      round((t("finished_at") - t("created_at")).total_seconds()),
      sum(f["attempts"] > 1 for f in j["frames"]))' "$TMP/job.json")
echo
printf '%-28s %s\n' \
  "frames" "$FRAMES" \
  "first frame started after" "${FIRST}s (workers start from 0)" \
  "peak workers" "$PEAK" \
  "spot node killed" "$NODE at $KILL_AT frames" \
  "frames retried" "$RETRIED" \
  "job time" "${TOOK}s (submit to last frame)" \
  "back to 0 workers" "${ZERO}s after the job" \
  "every frame exactly once" "$VERDICT"
[[ "$VERDICT" == PASS ]] || exit 1
