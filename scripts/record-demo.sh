#!/usr/bin/env bash
# Phase 9: record the demo video on kind.
# Playwright drives the web UI (ui/e2e/demo.spec.ts) while demo.sh kills a node
# and checks every frame; ffmpeg then makes:
#   docs/demo/demo.mp4         the whole run, 4x speed
#   docs/demo/demo.gif         a short loop for the README, 20x speed (~5 MB)
#   docs/demo/demo-output.txt  demo.sh's output (the numbers in the README)
set -euo pipefail
cd "$(dirname "$0")/.."
FRAMES=${1:-100}
OUT=docs/demo; mkdir -p "$OUT"
W=$(mktemp -d); PIDS=()
cleanup() { for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done; rm -rf "$W"; }
trap cleanup EXIT
log() { printf '\033[1m[%s] %s\033[0m\n' "$(date +%H:%M:%S)" "$*"; }

GRAFANA_PASSWORD=$(grep '^GRAFANA_ADMIN_PASSWORD=' .env | cut -d= -f2-)

# Reuse `make ui` / `make grafana` if they are already running.
forward() {  # forward <namespace> <service> <local:remote> <url>
  curl -sf -o /dev/null "$4" && return 0
  kubectl -n "$1" port-forward "svc/$2" "$3" >/dev/null 2>&1 &
  PIDS+=($!)
  for _ in $(seq 60); do curl -sf -o /dev/null "$4" && return 0; sleep 0.5; done
  echo "cannot reach $4"; return 1
}
forward reelfarm ui 3001:3001 http://localhost:3001/
forward monitoring monitoring-grafana 3000:80 http://localhost:3000/api/health

log "waiting for workers to be at zero"
until [[ "$(kubectl -n reelfarm get deploy worker -o jsonpath='{.status.replicas}')" =~ ^0?$ ]]; do sleep 3; done

log "recording: the browser submits $FRAMES frames"
( cd ui && DEMO_JOB_FILE="$W/job" DEMO_DONE_FILE="$W/done" DEMO_VIDEO="$W/raw.webm" \
    DEMO_FRAMES="$FRAMES" GRAFANA_PASSWORD="$GRAFANA_PASSWORD" \
    pnpm exec playwright test e2e/demo.spec.ts ) > "$W/playwright.log" 2>&1 &
PW=$!; PIDS+=($PW)
for _ in $(seq 120); do [[ -s "$W/job" ]] && break; sleep 1; done
[[ -s "$W/job" ]] || { cat "$W/playwright.log"; exit 1; }

DEMO_JOB=$(cat "$W/job") ./scripts/demo.sh | tee "$W/demo.txt"
sed 's/\x1b\[[0-9;]*m//g' "$W/demo.txt" > "$OUT/demo-output.txt"
# Prometheus scrapes every 30 s: let it see the zero before Grafana is shown.
log "waiting 45 s for Prometheus to record the scale-down"
sleep 45
touch "$W/done"

log "browser shows Grafana for the run"
wait "$PW" || { cat "$W/playwright.log"; exit 1; }

log "encoding"
ffmpeg -loglevel error -y -i "$W/raw.webm" -vf "setpts=PTS/4,fps=30" \
  -c:v libx264 -pix_fmt yuv420p -crf 28 -movflags +faststart -an "$OUT/demo.mp4"
ffmpeg -loglevel error -y -i "$OUT/demo.mp4" -vf \
  "setpts=PTS/5,fps=10,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
  "$OUT/demo.gif"
ls -lh "$OUT"
