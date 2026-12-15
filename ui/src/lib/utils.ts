import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Render costs are fractions of a cent: show 3 significant digits. */
export function usd(x: number | null | undefined) {
  if (x == null) return "–";
  if (x === 0) return "$0";
  return x >= 1 ? `$${x.toFixed(2)}` : `$${x.toPrecision(3)}`;
}

export function grams(x: number | null | undefined) {
  if (x == null) return "–";
  if (x === 0) return "0 g";
  return x >= 1000 ? `${(x / 1000).toFixed(2)} kg` : `${x.toPrecision(3)} g`;
}

export function duration(from?: string | null, to?: string | null) {
  if (!from) return "–";
  const s = Math.round(((to ? Date.parse(to) : Date.now()) - Date.parse(from)) / 1000);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

/** A length of time in seconds, e.g. 42s or 3m 05s. */
export function secs(x: number | null | undefined) {
  if (x == null) return "–";
  const s = Math.round(x);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
}

export function ago(ts: string) {
  const s = Math.round((Date.now() - Date.parse(ts)) / 1000);
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}
