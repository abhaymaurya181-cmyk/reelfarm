import type { Job } from "@/lib/api";

/** Stacked bar: done (green), rendering (blue), failed (red); the rest is queued. */
export function JobProgress({ progress }: { progress: Job["progress"] }) {
  const total = progress.total || 1;
  const pct = (n = 0) => `${(100 * n) / total}%`;
  return (
    <div
      className="flex h-2 w-full overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800"
      role="progressbar"
      aria-label="Frames done"
      aria-valuenow={progress.done ?? 0}
      aria-valuemin={0}
      aria-valuemax={progress.total}
    >
      <div className="bg-emerald-500 transition-all" style={{ width: pct(progress.done) }} />
      <div className="animate-pulse bg-sky-500 transition-all" style={{ width: pct(progress.rendering) }} />
      <div className="bg-rose-500 transition-all" style={{ width: pct(progress.failed) }} />
    </div>
  );
}
