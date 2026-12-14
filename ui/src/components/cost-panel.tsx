"use client";

import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { JobCost } from "@/lib/api";
import { grams, usd } from "@/lib/utils";
import { Card, CardContent, CardHeader, CardTitle } from "./ui/card";

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg bg-zinc-50 p-3 dark:bg-zinc-950">
      <div className="text-xs text-zinc-500">{label}</div>
      <div className="mt-0.5 text-lg font-semibold">{value}</div>
      {sub && <div className="text-xs text-zinc-500">{sub}</div>}
    </div>
  );
}

/** Horizontal bar comparing two numbers, e.g. spot vs on-demand. */
function Compare({ title, rows, fmt }: {
  title: string;
  rows: { label: string; value: number; color: string }[];
  fmt: (x: number) => string;
}) {
  const max = Math.max(...rows.map((r) => r.value), Number.MIN_VALUE);
  return (
    <div>
      <div className="mb-2 text-xs font-medium text-zinc-500">{title}</div>
      <div className="space-y-1.5">
        {rows.map((r) => (
          <div key={r.label} className="grid grid-cols-[8rem_1fr_5rem] items-center gap-2 text-sm">
            <span className="text-zinc-600 dark:text-zinc-400">{r.label}</span>
            <div className="h-3 rounded bg-zinc-100 dark:bg-zinc-800">
              <div className={`h-3 rounded ${r.color}`} style={{ width: `${(100 * r.value) / max}%` }} />
            </div>
            <span className="text-right tabular-nums">{fmt(r.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function CostPanel({ cost, error }: { cost?: JobCost; error?: string }) {
  if (error) return <p className="text-sm text-rose-600">Could not load cost: {error}</p>;
  if (!cost) return null;
  const m = cost.model;
  const perFrame = cost.frames.map((f) => ({ frame: f.frame, kept: f.cost_usd, wasted: f.wasted_usd }));

  return (
    <Card>
      <CardHeader>
        <CardTitle>Cost and carbon</CardTitle>
        <span className="text-xs text-zinc-500">
          prices as of {m.as_of} · {m.region} · estimates, see {m.methodology}
        </span>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
          <Stat label="Total cost" value={usd(cost.total_usd)} sub={`${cost.frames_done} frames`} />
          <Stat label="Per frame" value={usd(cost.usd_per_frame)} />
          <Stat label="Spot saved" value={`${cost.spot_savings_pct}%`} sub={usd(cost.spot_savings_usd)} />
          <Stat
            label="Wasted"
            value={usd(cost.wasted_usd)}
            sub={cost.estimated_attempts ? `${cost.estimated_attempts} killed, estimated` : "retries, failures"}
          />
          <Stat label="CO₂e" value={grams(cost.co2_g)} sub={`${cost.energy_wh.toPrecision(3)} Wh`} />
          <Stat label="CO₂e per frame" value={grams(cost.co2_g_per_frame)} />
        </div>

        <div className="grid gap-6 md:grid-cols-2">
          <Compare
            title="Cost: spot vs if all on-demand"
            fmt={usd}
            rows={[
              { label: "Spot (actual)", value: cost.total_usd, color: "bg-indigo-500" },
              { label: "On-demand", value: cost.on_demand_usd, color: "bg-zinc-400" },
            ]}
          />
          <Compare
            title={`CO₂e: same energy on a cleaner grid`}
            fmt={grams}
            rows={[
              { label: `${m.region} (${m.grid_g_per_kwh[m.region]} g/kWh)`, value: cost.co2_g, color: "bg-amber-500" },
              {
                label: `${m.clean_region} (${m.grid_g_per_kwh[m.clean_region]} g/kWh)`,
                value: cost.co2_g_in_clean_region,
                color: "bg-emerald-500",
              },
            ]}
          />
        </div>

        <div>
          <div className="mb-2 text-xs font-medium text-zinc-500">Cost per frame (kept result vs wasted attempts)</div>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={perFrame} margin={{ left: 8, right: 8 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" strokeOpacity={0.1} />
                <XAxis dataKey="frame" tick={{ fontSize: 12 }} stroke="currentColor" strokeOpacity={0.4} />
                <YAxis tickFormatter={(v: number) => usd(v)} width={72} tick={{ fontSize: 12 }}
                       stroke="currentColor" strokeOpacity={0.4} />
                <Tooltip
                  formatter={(v) => usd(Number(v))}
                  labelFormatter={(l) => `Frame ${l}`}
                  contentStyle={{ fontSize: 12 }}
                />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="kept" stackId="c" fill="#6366f1" name="kept" />
                <Bar dataKey="wasted" stackId="c" fill="#f59e0b" name="wasted" />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
