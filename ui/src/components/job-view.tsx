"use client";

import Link from "next/link";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Waypoints } from "lucide-react";
import { api, isActive, type Job } from "@/lib/api";
import { duration, secs } from "@/lib/utils";
import { CostPanel } from "./cost-panel";
import { FrameGrid } from "./frame-grid";
import { StatusBadge } from "./ui/badge";
import { JobProgress } from "./ui/progress";

/** Grafana Explore, Tempo datasource, TraceQL: the trace that published this job's frames. */
function traceLink(grafanaUrl: string, jobId: string) {
  const panes = {
    a: {
      datasource: "tempo",
      queries: [{
        refId: "A",
        datasource: { type: "tempo", uid: "tempo" },
        queryType: "traceql",
        query: `{ span.job.id = "${jobId}" && name = "nats.publish" }`,
      }],
      range: { from: "now-24h", to: "now" },
    },
  };
  return `${grafanaUrl}/explore?schemaVersion=1&orgId=1&panes=${encodeURIComponent(JSON.stringify(panes))}`;
}

export function JobView({ id, grafanaUrl }: { id: string; grafanaUrl: string }) {
  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () => api.job(id),
    refetchInterval: (q) => (q.state.data && !isActive(q.state.data.status) ? false : 2000),
  });
  const running = !job.data || isActive(job.data.status);
  const cost = useQuery({
    // Status in the key: when the job turns "done", fetch once more. Otherwise
    // polling stops with a cost up to 4 s old (it showed 99 of 100 frames).
    queryKey: ["cost", id, job.data?.status],
    queryFn: () => api.cost(id),
    refetchInterval: running ? 4000 : false,
    placeholderData: keepPreviousData, // no flicker when the key changes
  });

  if (job.isError) return <p className="text-rose-600">Could not load job: {job.error.message}</p>;
  if (!job.data) return <p className="text-zinc-500">Loading…</p>;
  const j = job.data;

  return (
    <div className="space-y-6">
      <div>
        <Link href="/" className="inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
          <ArrowLeft className="size-4" aria-hidden /> Jobs
        </Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="font-mono text-lg font-semibold">{j.id}</h1>
          <StatusBadge status={j.status} />
          <a
            href={traceLink(grafanaUrl, j.id)}
            target="_blank"
            rel="noreferrer"
            className="ml-auto inline-flex items-center gap-1 text-sm text-indigo-600 hover:underline dark:text-indigo-400"
          >
            <Waypoints className="size-4" aria-hidden /> Open trace in Grafana
          </a>
        </div>
        <p className="mt-1 text-sm text-zinc-500">
          {j.scene} · frames {j.frame_start}–{j.frame_end} · {j.samples} samples · {j.resolution_pct}% · {duration(j.started_at, j.finished_at)}
        </p>
        <EstimateLine job={j} />
        <div className="mt-3 max-w-xl"><JobProgress progress={j.progress} /></div>
      </div>
      <FrameGrid jobId={j.id} frames={j.frames ?? []} />
      <CostPanel cost={cost.data} error={cost.error?.message} />
    </div>
  );
}

/** The estimate made at submit next to what the kept frames took (ML-3). */
function EstimateLine({ job }: { job: Job }) {
  if (job.predicted_seconds == null) return null;
  const frames = job.frames ?? [];
  const actual = frames.reduce((sum, f) => sum + (f.status === "done" ? (f.wall_seconds ?? 0) : 0), 0);
  const done = job.status === "done";
  const off = done && actual > 0 ? Math.round((100 * (actual - job.predicted_seconds)) / job.predicted_seconds) : null;
  return (
    <p className="mt-1 text-sm text-zinc-500">
      Estimated {secs(job.predicted_seconds)} of render time (model v{job.model_version})
      {done && <> · took {secs(actual)} ({off! >= 0 ? "+" : ""}{off}%)</>}
    </p>
  );
}

