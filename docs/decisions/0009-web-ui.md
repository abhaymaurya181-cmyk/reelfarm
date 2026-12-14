# 0009: Web UI

- **Status:** accepted
- **Date:** 2026-12-14

## Context

Grafana shows the farm's health, but nobody submits a job or looks at one shot
there. Phase 7 adds a small web UI: a jobs list, a "new job" form, a live frame
grid with thumbnails, and the cost and carbon of each job.

## Decisions

### Next.js (App Router) + TypeScript, in `ui/`
Next.js 16, React 19, `output: "standalone"`, Node 24 image, non-root, read-only
root filesystem.
- *Rejected:* Vite single-page app. Simpler to build, but the browser would need to
  reach the API itself (CORS, one more exposed service).

### Backend-for-frontend
The browser calls only `/api/*` on the UI. A route handler forwards an
**allowlist** (`GET jobs`, `jobs/<uuid>[/cost|attempts|frames/<n>/image]`,
`scenes`; `POST jobs`) to `http://api:8000` inside the cluster. `/metrics`,
`/readyz` and anything new stay private until they are added on purpose.
- Only one service needs an Ingress on GKE. The API and S3 stay internal.
- Frame PNGs are streamed by the API (`GET /jobs/{id}/frames/{n}/image`) with
  `Cache-Control: immutable`: the key is fixed per frame and "done" is final.

### Polling with TanStack Query
2 s while a job is queued or running, off when it is finished (the jobs list
drops to every 15 s). Frames take about 13 s, so 2 s feels live.
- *Rejected for now:* Server-Sent Events from the API (push, but a streaming
  endpoint and connection handling). A good upgrade later.

### Types generated from the API's OpenAPI schema
`make api-types` exports `app.openapi()` from the Python code (no cluster
needed) into `ui/openapi.json`, then `openapi-typescript` writes
`ui/src/lib/schema.d.ts`. Both are committed. A renamed API field breaks
`pnpm build`, not the page.

### Tailwind CSS v4 + shadcn-style components in the repo, Recharts
Card, Button, Badge and Progress are written in the repo in the shadcn pattern
(`cva` + `tailwind-merge`), with no Radix dependency because nothing needs it yet.
Light and dark mode follow the OS.

## Consequences

- One more Deployment (about 50m CPU, 128 MiB) on the on-demand node. It does not
  scale to zero; it is tiny.
- No login. Local only for now; Phase 8 decides how to protect it on GKE
  (IAP or a private Ingress).
- The "Open trace" link builds a Grafana Explore URL (TraceQL on `job.id`) using
  `GRAFANA_URL`, which defaults to `make grafana`'s `localhost:3000`.
