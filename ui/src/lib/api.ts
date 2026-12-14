// Typed API calls. Types come from the API's OpenAPI schema (pnpm gen:api),
// so a renamed or removed field breaks the build, not the page.
import type { components } from "./schema";

type S = components["schemas"];
export type Job = S["JobOut"];
export type Frame = S["FrameOut"];
export type JobIn = S["JobIn"];
export type JobCost = S["JobCost"];
export type Scene = S["SceneOut"];

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`/api/${path}`);
  if (!res.ok) throw new Error(`${path}: ${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export const api = {
  jobs: () => get<Job[]>("jobs?limit=50"),
  job: (id: string) => get<Job>(`jobs/${id}`),
  cost: (id: string) => get<JobCost>(`jobs/${id}/cost`),
  scenes: () => get<Scene[]>("scenes"),
  frameImage: (id: string, frame: number) => `/api/jobs/${id}/frames/${frame}/image`,
  async submit(body: JobIn): Promise<Job> {
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const detail = await res.json().catch(() => null);
      const msg = detail?.detail?.[0]?.msg ?? detail?.detail ?? res.statusText;
      throw new Error(String(msg));
    }
    return res.json() as Promise<Job>;
  },
};

export const isActive = (status: string) => status === "queued" || status === "running";
