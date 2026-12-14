#!/usr/bin/env bash
# Phase 4: break things mid-job and check every frame still ends up right.
#   ./scripts/chaos.sh            # all scenarios
#   ./scripts/chaos.sh 2 3        # only some
# Scenarios (see docs/decisions/0005-chaos-testing.md):
#   1 pod-sigkill   SIGKILL a worker mid-frame            (OOM kill, crash)
#   2 spot-preempt  taint + drain 25 s + docker stop node (GKE spot reclaim)
#   3 node-crash    docker kill a spot node mid-job       (hardware failure)
#   4 api-restart   delete the API pod mid-job            (API crash, redeploy)
#   5 poison-frame  job with a scene that does not exist  (bad input)
set -uo pipefail
cd "$(dirname "$0")/.."
NS=reelfarm; PORT=18000; API="http://localhost:$PORT"
SCENE=demo-c3.blend; SAMPLES=16
TMP=$(mktemp -d); PF=""
RESULTS=()

log() { printf '\033[1m[%s] %s\033[0m\n' "$(date +%H:%M:%S)" "$*"; }

# --- API access (the port-forward dies with its pod, so re-open it when needed)
api_up() {
  curl -sf "$API/healthz" >/dev/null 2>&1 && return 0
  [[ -n "$PF" ]] && kill "$PF" 2>/dev/null
  kubectl -n "$NS" wait --for=condition=Ready pod -l app.kubernetes.io/name=api --timeout=120s >/dev/null
  kubectl -n "$NS" port-forward svc/api "$PORT:8000" >/dev/null 2>&1 &
  PF=$!
  for _ in $(seq 1 30); do curl -sf "$API/healthz" >/dev/null 2>&1 && return 0; sleep 0.5; done
  return 1
}
api_get() { for _ in 1 2 3 4 5; do api_up && curl -sf "$API$1" && return 0; sleep 2; done; return 1; }

cleanup() {
  [[ -n "$PF" ]] && kill "$PF" 2>/dev/null
  for n in reelfarm-worker2 reelfarm-worker3; do restore_node "$n" quiet; done
  [[ -d "$TMP" ]] && rm -r "$TMP"
}
trap cleanup EXIT

submit() {  # submit <frames> [scene] -> prints job id
  api_up || { echo "API not reachable" >&2; return 1; }
  curl -sf -X POST "$API/jobs" -H 'content-type: application/json' \
    -d "{\"scene\":\"${2:-$SCENE}\",\"frame_start\":1,\"frame_end\":$1,\"samples\":$SAMPLES}" |
    python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])'
}

progress() {  # progress <job> <field>  (status | done | rendering | queued | failed)
  api_get "/jobs/$1" | python3 -c "import sys,json; j=json.load(sys.stdin); print(j['status'] if '$2'=='status' else j['progress']['$2'])"
}

wait_for() {  # wait_for <job> <field> <min value> <timeout s>
  local end=$((SECONDS + $4)) v
  while (( SECONDS < end )); do
    v=$(progress "$1" "$2" 2>/dev/null) && [[ "$v" =~ ^[0-9]+$ ]] && (( v >= $3 )) && return 0
    sleep 2
  done
  return 1
}

wait_finished() {  # wait_finished <job> <timeout s>
  local end=$((SECONDS + $2)) s
  while (( SECONDS < end )); do
    s=$(progress "$1" status 2>/dev/null); [[ "$s" == done || "$s" == failed ]] && return 0
    sleep 3
  done
  return 1
}

rendering_attempt() {  # a "<pod> <node>" that is rendering right now for this job
  api_get "/jobs/$1/attempts" | python3 -c '
import sys, json
a = [x for x in json.load(sys.stdin) if x["status"] == "started"]
print(a[-1]["pod"], a[-1]["node"]) if a else print("")'
}

restore_node() {  # bring a stopped/killed node back and make it schedulable again
  local n=$1
  if [[ "$(docker inspect -f '{{.State.Running}}' "$n" 2>/dev/null)" != true ]]; then
    [[ "${2:-}" == quiet ]] || log "restoring $n"
    docker start "$n" >/dev/null
  fi
  kubectl wait --for=condition=Ready "node/$n" --timeout=180s >/dev/null 2>&1
  kubectl uncordon "$n" >/dev/null 2>&1
  kubectl taint node "$n" cloud.google.com/impending-node-termination- >/dev/null 2>&1
  return 0
}

check() {  # check <scenario> <job> <expect> <seconds taken>
  local name=$1 job=$2 expect=$3 took=$4 pngs
  api_get "/jobs/$job" > "$TMP/job.json"
  api_get "/jobs/$job/attempts" > "$TMP/att.json"
  pngs=$(kubectl -n "$NS" exec deploy/seaweedfs -- wget -qO- --header='Accept: application/json' \
    "http://127.0.0.1:8888/buckets/frames/jobs/$job/?limit=10000" 2>/dev/null |
    python3 -c 'import sys,json
try: e = json.load(sys.stdin).get("Entries") or []
except Exception: e = []
print(sum(x["FullPath"].endswith(".png") for x in e))')
  local out; out=$(python3 scripts/chaos_check.py "$expect" "$TMP/job.json" "$TMP/att.json" "${pngs:-0}")
  echo "    $out"
  RESULTS+=("$name|$took|$out")
}

# --- scenarios ---------------------------------------------------------------

s1_pod_sigkill() {
  local job t0=$SECONDS pod node cid pid
  job=$(submit 12) || return 1; log "job $job (12 frames)"
  wait_for "$job" rendering 1 180 || { log "nothing started"; return 1; }
  sleep 3
  read -r pod node <<<"$(rendering_attempt "$job")"
  cid=$(docker exec "$node" crictl ps -q --label "io.kubernetes.pod.name=$pod" --name worker | head -1)
  pid=$(docker exec "$node" crictl inspect --output go-template --template '{{.info.pid}}' "$cid")
  log "SIGKILL $pod on $node (pid $pid on the node)"
  docker exec "$node" sh -c "kill -9 $pid"
  wait_finished "$job" 400; check pod-sigkill "$job" done $((SECONDS - t0))
}

s2_spot_preempt() {
  local job t0=$SECONDS pod node
  job=$(submit 16) || return 1; log "job $job (16 frames)"
  wait_for "$job" rendering 2 180 || return 1
  sleep 3
  read -r pod node <<<"$(rendering_attempt "$job")"
  log "spot preemption of $node: taint, drain (25 s grace), then stop the node"
  kubectl taint node "$node" cloud.google.com/impending-node-termination=true:NoSchedule --overwrite >/dev/null
  kubectl drain "$node" --ignore-daemonsets --delete-emptydir-data --force --grace-period=25 --timeout=45s >/dev/null 2>&1
  docker stop -t 5 "$node" >/dev/null
  log "$node is down"
  wait_finished "$job" 400; local took=$((SECONDS - t0))
  restore_node "$node"
  check spot-preempt "$job" done "$took"
}

s3_node_crash() {
  local job t0=$SECONDS pod node
  job=$(submit 16) || return 1; log "job $job (16 frames)"
  wait_for "$job" rendering 2 180 || return 1
  sleep 3
  read -r pod node <<<"$(rendering_attempt "$job")"
  log "docker kill $node (no warning)"
  docker kill "$node" >/dev/null
  wait_finished "$job" 600; local took=$((SECONDS - t0))
  restore_node "$node"
  check node-crash "$job" done "$took"
}

s4_api_restart() {
  local job t0=$SECONDS
  job=$(submit 12) || return 1; log "job $job (12 frames)"
  wait_for "$job" done 2 300 || return 1
  log "deleting the API pod"
  kubectl -n "$NS" delete pod -l app.kubernetes.io/name=api --wait=false >/dev/null
  sleep 5
  wait_finished "$job" 400; check api-restart "$job" done $((SECONDS - t0))
}

s5_poison_frame() {
  local job t0=$SECONDS
  job=$(submit 2 does-not-exist.blend) || return 1; log "job $job (2 frames, missing scene)"
  wait_finished "$job" 300; check poison-frame "$job" failed $((SECONDS - t0))
}

# --- main ----------------------------------------------------------------------
NAMES=(_ s1_pod_sigkill s2_spot_preempt s3_node_crash s4_api_restart s5_poison_frame)
WANT=("$@"); [[ ${#WANT[@]} -eq 0 ]] && WANT=(1 2 3 4 5)
api_up || { echo "API not reachable; run make deploy"; exit 1; }
for n in "${WANT[@]}"; do
  log "=== scenario $n: ${NAMES[$n]#s?_}"
  "${NAMES[$n]}" || RESULTS+=("${NAMES[$n]#s?_}|-|{\"result\": \"FAIL\", \"problems\": [\"scenario did not run to the end\"]}")
done

echo
python3 - "${RESULTS[@]}" <<'PY'
import json, sys
rows = [r.split("|", 2) for r in sys.argv[1:]]
print(f"{'scenario':<14}{'result':<8}{'time':>6}{'frames':>8}{'attempts':>10}{'extra':>7}{'wasted s':>10}  nodes")
bad = 0
for name, took, js in rows:
    d = json.loads(js)
    bad += d["result"] != "PASS"
    print(f"{name:<14}{d['result']:<8}{took + 's':>6}{d.get('frames', '-'):>8}{d.get('attempts', '-'):>10}"
          f"{d.get('extra_attempts', '-'):>7}{d.get('wasted_s', '-'):>10}  {' '.join(n.replace('reelfarm-', '') for n in d.get('nodes', []))}")
    for p in d.get("problems", []):
        print(f"    - {p}")
print(f"\n{len(rows) - bad}/{len(rows)} scenarios passed")
sys.exit(1 if bad else 0)
PY
