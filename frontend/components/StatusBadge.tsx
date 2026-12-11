import React from "react";

const STATUS_STYLES: Record<string, string> = {
  READY: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  conclusive: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  FAILED: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  failed: "bg-rose-500/15 text-rose-300 border-rose-500/30",
  inconclusive: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  INCONCLUSIVE: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  REGISTERED: "bg-slate-700/60 text-slate-300 border-slate-600",
  running: "bg-cyan-500/15 text-cyan-300 border-cyan-500/30",
  created: "bg-slate-700/60 text-slate-300 border-slate-600",
};

export function StatusBadge({ status }: { status: string }) {
  const cls =
    STATUS_STYLES[status] ??
    "bg-indigo-500/15 text-indigo-300 border-indigo-500/30";
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium uppercase tracking-wide ${cls}`}
    >
      {status}
    </span>
  );
}
