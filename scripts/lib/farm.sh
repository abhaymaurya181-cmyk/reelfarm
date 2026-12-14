# Shared helpers for scripts that drive a job through the API and check it
# (chaos.sh, demo.sh). Source it after setting NS, PORT, API, SCENE, SAMPLES,
# TMP and RESULTS; it sets PF (the API port-forward's pid).
PF=""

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
