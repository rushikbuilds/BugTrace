"use client";

import Link from "next/link";
import { Bug, FolderGit2, ShieldCheck } from "lucide-react";

export function Navbar() {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-800 bg-surface-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3.5">
        <Link href="/" className="flex items-center gap-2.5 text-slate-100 hover:text-cyan-400">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-cyan-500/15 text-cyan-400 ring-1 ring-cyan-500/30">
            <Bug className="h-5 w-5" />
          </div>
          <div>
            <span className="text-sm font-semibold tracking-tight">AI Root Cause Analyzer</span>
            <span className="ml-2 hidden rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-medium text-slate-400 sm:inline">
              LangGraph + Grok
            </span>
          </div>
        </Link>

        <nav className="flex items-center gap-4 text-sm">
          <Link
            href="/"
            className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-slate-300 transition hover:bg-slate-800 hover:text-white"
          >
            <FolderGit2 className="h-4 w-4" />
            Dashboard
          </Link>
          <Link
            href="/debug"
            className="flex items-center gap-1.5 rounded-md bg-cyan-600 px-3 py-1.5 font-medium text-white transition hover:bg-cyan-500"
          >
            <Bug className="h-4 w-4" />
            New Investigation
          </Link>
          <span
            title="Repository source code is strictly read-only"
            className="hidden items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-300 md:flex"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            Read-Only Safe Mode
          </span>
        </nav>
      </div>
    </header>
  );
}
