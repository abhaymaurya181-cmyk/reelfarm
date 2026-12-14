"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { api, isActive } from "@/lib/api";
import { ago, duration } from "@/lib/utils";
import { StatusBadge } from "./ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";
import { JobProgress } from "./ui/progress";

export function JobsTable() {
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: api.jobs,
    // Poll only while something is happening; idle pages make no requests.
    refetchInterval: (q) => (q.state.data?.some((j) => isActive(j.status)) ? 2000 : 15000),
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Jobs</CardTitle>
        {jobs.isFetching && <span className="text-xs text-zinc-500">updating…</span>}
      </CardHeader>
      <CardContent className="px-0 pb-2">
        {jobs.isError && <p className="px-5 text-sm text-rose-600">Could not load jobs: {jobs.error.message}</p>}
        {jobs.data?.length === 0 && <p className="px-5 text-sm text-zinc-500">No jobs yet. Submit one →</p>}
        {jobs.data && jobs.data.length > 0 && (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-zinc-500">
              <tr>
                <th className="px-5 py-2 font-medium">Job</th>
                <th className="px-2 py-2 font-medium">Status</th>
                <th className="w-1/3 px-2 py-2 font-medium">Frames</th>
                <th className="px-2 py-2 font-medium">Time</th>
                <th className="px-5 py-2 text-right font-medium">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {jobs.data.map((j) => (
                <tr key={j.id} className="border-t border-zinc-100 hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800/50">
                  <td className="px-5 py-2.5">
                    <Link href={`/jobs/${j.id}`} className="font-mono text-indigo-600 hover:underline dark:text-indigo-400">
                      {j.id.slice(0, 8)}
                    </Link>
                    <div className="text-xs text-zinc-500">{j.scene} · {j.samples} samples</div>
                  </td>
                  <td className="px-2"><StatusBadge status={j.status} /></td>
                  <td className="px-2">
                    <JobProgress progress={j.progress} />
                    <div className="mt-1 text-xs text-zinc-500">
                      {j.progress.done ?? 0}/{j.progress.total} done
                      {(j.progress.failed ?? 0) > 0 && <span className="text-rose-600"> · {j.progress.failed} failed</span>}
                    </div>
                  </td>
                  <td className="px-2 text-zinc-600 dark:text-zinc-400">{duration(j.started_at, j.finished_at)}</td>
                  <td className="px-5 text-right text-zinc-500">{ago(j.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}
