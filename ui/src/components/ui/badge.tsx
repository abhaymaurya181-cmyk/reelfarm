import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium", {
  variants: {
    tone: {
      gray: "bg-zinc-100 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300",
      blue: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-300",
      green: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300",
      red: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300",
      amber: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
    },
  },
  defaultVariants: { tone: "gray" },
});

export function Badge({ className, tone, ...props }: React.ComponentProps<"span"> & VariantProps<typeof badge>) {
  return <span className={cn(badge({ tone }), className)} {...props} />;
}

const TONES = { queued: "gray", running: "blue", rendering: "blue", done: "green", failed: "red" } as const;

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={TONES[status as keyof typeof TONES] ?? "gray"}>{status}</Badge>;
}
