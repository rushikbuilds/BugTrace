"use client";

import { use } from "react";
import Link from "next/link";
import { Activity, ArrowLeft, CheckCircle2, Loader2 } from "lucide-react";
import { RootCauseReportView } from "@/components/RootCauseReportView";
import { StatusBadge } from "@/components/StatusBadge";
import { useDebugSessionStream } from "@/hooks/useDebugSessionStream";

export default function DebugSessionDetailPage({
  params,
}: {
  params: Promise<{ sessionId: string }>;
}) {
  const { sessionId } = use(params);
  const { session, events, error, loading } = useDebugSessionStream(sessionId);

  if (loading && !session) {
    return <p className="text-sm text-slate-400">Connecting to investigation stream...</p>;
  }

  if (error) {
    return <p className="text-sm text-rose-400">{error}</p>;
  }

  if (!session) {
    return <p className="text-sm text-slate-400">Session not found.</p>;
  }

  const isRunning = session.status === "created" || session.status === "running";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            href={`/repositories/${session.repository_id}`}
            className="mb-2 inline-flex items-center gap-1 text-xs text-slate-400 hover:text-cyan-400"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to Repository
          </Link>
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-bold text-white">{session.query}</h1>
            <StatusBadge status={session.status} />
          </div>
          <p className="mt-1 font-mono text-xs text-slate-500">
            {session.id} • Tokens used: {session.token_usage?.total_tokens ?? 0}
          </p>
        </div>
      </div>

      {/* Live SSE Investigation Progress */}
      <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
          {isRunning ? (
            <Loader2 className="h-4 w-4 animate-spin text-cyan-400" />
          ) : (
            <Activity className="h-4 w-4 text-emerald-400" />
          )}
          Investigation Progress Timeline
        </div>
        <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
          {events.map((evt, idx) => (
            <div
              key={idx}
              className="flex items-start justify-between gap-3 rounded-lg border border-slate-800/80 bg-surface-950 px-3.5 py-2 text-xs"
            >
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
                <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-cyan-300">
                  {evt.event}
                </span>
                <span className="text-slate-200">{evt.message}</span>
              </div>
              <span className="shrink-0 font-mono text-[11px] text-slate-500">
                {evt.timestamp ? new Date(evt.timestamp).toLocaleTimeString() : ""}
              </span>
            </div>
          ))}
          {events.length === 0 && (
            <p className="text-xs text-slate-400">Waiting for orchestrator events...</p>
          )}
        </div>
      </section>

      {/* Final Report */}
      {session.final_report && (
        <RootCauseReportView
          repositoryId={session.repository_id}
          report={session.final_report}
        />
      )}
    </div>
  );
}
