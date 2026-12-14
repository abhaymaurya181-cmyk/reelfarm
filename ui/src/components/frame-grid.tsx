"use client";

import { RotateCcw } from "lucide-react";
import { api, type Frame } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";

const TILE: Record<string, string> = {
  queued: "border-dashed border-zinc-300 bg-zinc-100 dark:border-zinc-700 dark:bg-zinc-900",
  rendering: "border-sky-400 bg-sky-50 animate-pulse dark:bg-sky-950",
  done: "border-emerald-400 bg-emerald-50 dark:bg-emerald-950",
  failed: "border-rose-400 bg-rose-50 dark:bg-rose-950",
};

/** "reelfarm-worker2" -> "worker2"; GKE "gke-reelfarm-spot-e51c31de-66vb" -> "spot-66vb". */
function shortNode(node: string) {
  const gke = node.match(/^gke-reelfarm-([a-z-]+?)-[0-9a-f]{8}-(\w+)$/);
  return gke ? `${gke[1]}-${gke[2]}` : node.replace(/^reelfarm-/, "");
}

function tooltip(f: Frame) {
  const parts = [`frame ${f.frame}: ${f.status}`];
  if (f.node) parts.push(`node ${f.node}`);
  if (f.wall_seconds) parts.push(`${f.wall_seconds.toFixed(1)} s`);
  if (f.attempts > 1) parts.push(`${f.attempts} attempts`);
  if (f.error) parts.push(f.error.slice(-200));
  return parts.join("\n");
}

export function FrameGrid({ jobId, frames }: { jobId: string; frames: Frame[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Frames</CardTitle>
        <div className="flex gap-3 text-xs text-zinc-500">
          {["queued", "rendering", "done", "failed"].map((s) => (
            <span key={s} className="inline-flex items-center gap-1">
              <span className={cn("inline-block size-2.5 rounded-sm border", TILE[s])} />{s}
            </span>
          ))}
        </div>
      </CardHeader>
      <CardContent>
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-2">
          {frames.map((f) => (
            <li
              key={f.frame}
              title={tooltip(f)}
              className={cn("relative aspect-video overflow-hidden rounded-lg border", TILE[f.status] ?? TILE.queued)}
            >
              {f.status === "done" && (
                // Plain <img>: the API sends long cache headers, and next/image would re-encode PNGs.
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={api.frameImage(jobId, f.frame)}
                  alt={`Frame ${f.frame}`}
                  loading="lazy"
                  className="absolute inset-0 size-full object-cover"
                />
              )}
              <span className="absolute left-1.5 top-1 rounded bg-black/55 px-1.5 text-xs font-medium text-white">
                {f.frame}
              </span>
              {f.attempts > 1 && (
                <span
                  className="absolute right-1.5 top-1 inline-flex items-center gap-0.5 rounded bg-amber-500 px-1 text-xs font-medium text-white"
                  aria-label={`${f.attempts} attempts`}
                >
                  <RotateCcw className="size-3" aria-hidden />{f.attempts}
                </span>
              )}
              {f.node && (
                <span className="absolute bottom-1 left-1.5 rounded bg-black/55 px-1 text-[10px] text-white">
                  {shortNode(f.node)}
                </span>
              )}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
