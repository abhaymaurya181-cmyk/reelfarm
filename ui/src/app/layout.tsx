import type { Metadata } from "next";
import Link from "next/link";
import { Clapperboard } from "lucide-react";
import { Providers } from "./providers";
import "./globals.css";

export const metadata: Metadata = {
  title: "ReelFarm",
  description: "Render farm on Kubernetes with per-frame cost and carbon",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans">
        <header className="border-b border-zinc-200 bg-white/80 backdrop-blur dark:border-zinc-800 dark:bg-zinc-900/80">
          <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
            <Link href="/" className="flex items-center gap-2 font-semibold">
              <Clapperboard className="size-5 text-indigo-500" aria-hidden />
              ReelFarm
            </Link>
            <span className="text-sm text-zinc-500">render farm · cost · carbon</span>
          </div>
        </header>
        <Providers>
          <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
