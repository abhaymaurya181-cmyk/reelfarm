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
TMP=$(mktemp -d)
RESULTS=()

source scripts/lib/farm.sh

cleanup() {
  [[ -n "$PF" ]] && kill "$PF" 2>/dev/null
  for n in reelfarm-worker2 reelfarm-worker3; do restore_node "$n" quiet; done
  [[ -d "$TMP" ]] && rm -r "$TMP"
}
trap cleanup EXIT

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
