#!/usr/bin/env bash
# Phase 3 demo: print the queue and the worker count every 2 s, so you can see
# KEDA scale workers 0 -> N -> 0. Stop with Ctrl-C.
#   waiting  = frames in the queue nobody has taken yet
#   rendering = frames a worker has taken but not acked yet
set -euo pipefail
NS=reelfarm; PORT=18222

kubectl -n "$NS" port-forward svc/nats-headless "$PORT:8222" >/dev/null 2>&1 &
PF=$!; trap 'kill $PF 2>/dev/null' EXIT
for _ in $(seq 1 20); do curl -sf "localhost:$PORT/healthz" >/dev/null && break; sleep 0.5; done

printf '%-8s %8s %10s %8s  %s\n' time waiting rendering workers "pods per node"
while true; do
  read -r waiting rendering < <(curl -sf "localhost:$PORT/jsz?consumers=true" | python3 -c '
import json, sys
c = [c for a in json.load(sys.stdin).get("account_details", [])
       for s in a.get("stream_detail", []) if s["name"] == "FRAMES"
       for c in s.get("consumer_detail", []) if c["name"] == "workers"]
print(c[0]["num_pending"], c[0]["num_ack_pending"]) if c else print("? ?")') || { waiting="?"; rendering="?"; }
  workers=$(kubectl -n "$NS" get deploy worker -o jsonpath='{.status.readyReplicas}/{.spec.replicas}' 2>/dev/null)
  nodes=$(kubectl -n "$NS" get pods -l app.kubernetes.io/name=worker \
    -o jsonpath='{range .items[*]}{.spec.nodeName}{"\n"}{end}' 2>/dev/null | sed 's/reelfarm-//' | sort | uniq -c | awk '{printf "%s:%s ", $2, $1}')
  printf '%-8s %8s %10s %8s  %s\n' "$(date +%H:%M:%S)" "$waiting" "$rendering" "${workers:-0/0}" "$nodes"
  sleep 2
done
