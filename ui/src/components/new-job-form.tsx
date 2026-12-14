"use client";

import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { api, type JobIn } from "@/lib/api";
import { Button } from "./ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";

const field = "mt-1 w-full rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-sm dark:border-zinc-700 dark:bg-zinc-950";

export function NewJobForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const scenes = useQuery({ queryKey: ["scenes"], queryFn: api.scenes, staleTime: 60_000 });
  const submit = useMutation({
    mutationFn: api.submit,
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ["jobs"] });
      router.push(`/jobs/${job.id}`);
    },
  });

  function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const body: JobIn = {
      scene: String(f.get("scene")),
      frame_start: Number(f.get("frame_start")),
      frame_end: Number(f.get("frame_end")),
      samples: Number(f.get("samples")),
      resolution_pct: Number(f.get("resolution_pct")),
    };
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
            <select name="scene" className={field} required disabled={!scenes.data?.length}>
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
              <input name="frame_start" type="number" min={1} defaultValue={1} className={field} required />
            </label>
            <label className="block text-sm">
              Last frame
              <input name="frame_end" type="number" min={1} defaultValue={12} className={field} required />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm">
              Samples <span className="text-zinc-500">(quality)</span>
              <input name="samples" type="number" min={1} max={4096} defaultValue={16} className={field} required />
            </label>
            <label className="block text-sm">
              Resolution
              <select name="resolution_pct" defaultValue="100" className={field}>
                <option value="100">100% (final)</option>
                <option value="50">50%</option>
                <option value="25">25% (preview)</option>
              </select>
            </label>
          </div>
          <Button type="submit" className="w-full" disabled={submit.isPending || !scenes.data?.length}>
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
