"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play, Timer } from "lucide-react";
import { api, type Estimate, type JobIn } from "@/lib/api";
import { secs, usd } from "@/lib/utils";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";

const field = "mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950";

/** The value, once it has stopped changing for `ms`: one estimate per pause in typing. */
function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function NewJobForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const scenes = useQuery({ queryKey: ["scenes"], queryFn: api.scenes, staleTime: 60_000 });
  const [form, setForm] = useState({ scene: "", frame_start: 1, frame_end: 12, samples: 16, resolution_pct: 100 });
  const scene = form.scene || scenes.data?.[0]?.key || "";
  const body: JobIn = { ...form, scene };
  const valid = !!scene && body.frame_start >= 1 && body.frame_end >= body.frame_start && body.samples >= 1;

  const asked = useDebounced(body, 400);
  const estimate = useQuery({
    queryKey: ["estimate", asked],
    queryFn: () => api.estimate(asked),
    enabled: valid && !!asked.scene,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    retry: false,
  });

  const submit = useMutation({
    mutationFn: api.submit,
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ["jobs"] });
      router.push(`/jobs/${job.id}`);
    },
  });

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => ({ ...f, [k]: k === "scene" ? e.target.value : Number(e.target.value) }));

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    submit.mutate(body);
  }

  return (
    <Card className="h-fit">
      <CardHeader>
        <CardTitle>New job</CardTitle>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-3">
          <label className="block text-sm">
            Scene
            <select name="scene" value={scene} onChange={set("scene")} className={field} required
              disabled={!scenes.data?.length}>
              {scenes.data?.map((s) => (
                <option key={s.key} value={s.key}>{s.key}</option>
              ))}
            </select>
            {scenes.isError && <span className="text-xs text-rose-600">Could not list scenes</span>}
            {scenes.data?.length === 0 && <span className="text-xs text-zinc-500">No scenes: run make render-one</span>}
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">
              First frame
              <input name="frame_start" type="number" min={1} value={form.frame_start} onChange={set("frame_start")}
                className={field} required />
            </label>
            <label className="block text-sm">
              Last frame
              <input name="frame_end" type="number" min={1} value={form.frame_end} onChange={set("frame_end")}
                className={field} required />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">
              Samples <span className="text-zinc-500">(quality)</span>
              <input name="samples" type="number" min={1} max={4096} value={form.samples} onChange={set("samples")}
                className={field} required />
            </label>
            <label className="block text-sm">
              Resolution
              <select name="resolution_pct" value={form.resolution_pct} onChange={set("resolution_pct")} className={field}>
                <option value="100">100% (final)</option>
                <option value="50">50%</option>
                <option value="25">25% (preview)</option>
              </select>
            </label>
          </div>
          <EstimateBox estimate={estimate.data} loading={estimate.isFetching} failed={estimate.isError} />
          <Button type="submit" className="w-full" disabled={submit.isPending || !valid}>
            <Play className="size-4" aria-hidden />
            {submit.isPending ? "Submitting…" : "Render"}
          </Button>
          {submit.isError && <p className="text-sm text-rose-600" role="alert">{submit.error.message}</p>}
          <p className="text-xs text-zinc-500">
            Workers start from zero (KEDA), so the first frame takes ~10 s to begin.
          </p>
        </form>
      </CardContent>
    </Card>
  );
}

function EstimateBox({ estimate, loading, failed }: { estimate?: Estimate | null; loading: boolean; failed: boolean }) {
  if (estimate === null || failed) {
    return <p className="text-xs text-zinc-500">No estimate for this scene yet (no trained model or scene facts).</p>;
  }
  if (!estimate) {
    return <p className="text-xs text-zinc-500">{loading ? "Estimating…" : " "}</p>;
  }
  return (
    <div aria-label="Estimate" className={`rounded-lg bg-zinc-50 p-3 text-sm dark:bg-zinc-900 ${loading ? "opacity-60" : ""}`}>
      <div className="flex items-center gap-2 font-medium">
        <Timer className="size-4 text-indigo-500" aria-hidden />
        Estimate: ~{secs(estimate.wall_seconds)}
      </div>
      <p className="mt-1 text-xs text-zinc-500">
        {estimate.frames} frames × ~{secs(estimate.seconds_per_frame)} on {estimate.workers} workers ·{" "}
        {usd(estimate.spot_usd)} on spot, {usd(estimate.on_demand_usd)} on-demand · model v{estimate.model_version}
      </p>
    </div>
  );
}
