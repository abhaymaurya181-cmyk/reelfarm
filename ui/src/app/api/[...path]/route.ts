// Backend-for-frontend: the browser only talks to this Next.js server, which
// forwards a small allowlist of calls to the API inside the cluster. The API
// and S3 are never exposed, and there is no CORS to configure.
import type { NextRequest } from "next/server";

const API_URL = process.env.API_URL ?? "http://localhost:18000";
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const GET_PATHS = [
  /^jobs$/,
  new RegExp(`^jobs/${UUID}(/(cost|attempts|frames/\\d+/image))?$`),
  /^scenes$/,
];

type Ctx = { params: Promise<{ path: string[] }> };

async function forward(req: NextRequest, path: string, init: RequestInit = {}) {
  const res = await fetch(`${API_URL}/${path}${req.nextUrl.search}`, { ...init, cache: "no-store" });
  const headers = new Headers();
  for (const h of ["content-type", "cache-control"]) {
    const v = res.headers.get(h);
    if (v) headers.set(h, v);
  }
  return new Response(res.body, { status: res.status, headers });
}

export async function GET(req: NextRequest, ctx: Ctx) {
  const path = (await ctx.params).path.join("/");
  if (!GET_PATHS.some((re) => re.test(path))) return new Response("not found", { status: 404 });
  return forward(req, path);
}

export async function POST(req: NextRequest, ctx: Ctx) {
  const path = (await ctx.params).path.join("/");
  if (path !== "jobs" && path !== "estimate") return new Response("not found", { status: 404 });
  return forward(req, path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: await req.text(),
  });
}
