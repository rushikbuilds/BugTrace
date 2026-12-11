"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  GitCommit,
  GitPullRequest,
  ShieldAlert,
  Terminal,
  Wrench,
} from "lucide-react";
import { CodeEvidenceViewer } from "@/components/CodeEvidenceViewer";
import { StatusBadge } from "@/components/StatusBadge";
import type { EvidenceItem, RootCauseReport } from "@/types";

export function RootCauseReportView({
  repositoryId,
  report,
}: {
  repositoryId: string;
  report: RootCauseReport;
}) {
  const [viewerTarget, setViewerTarget] = useState<EvidenceItem | null>(null);

  const confidencePct = Math.round((report.root_cause?.confidence ?? 0) * 100);

  return (
    <div className="space-y-6">
      {/* Header Summary */}
      <div className="rounded-xl border border-slate-800 bg-surface-900 p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex items-center gap-2.5">
              <StatusBadge status={report.status} />
              <span className="text-xs text-slate-400">
                Confidence: <strong className="text-slate-200">{confidencePct}%</strong> (
                {report.confidence_assessment?.evidence_strength ?? "assessed"} evidence)
              </span>
              {report.indexed_commit && (
                <span className="font-mono text-xs text-slate-500">
                  commit {report.indexed_commit.slice(0, 8)}
                </span>
              )}
            </div>
            <h2 className="text-xl font-semibold text-white">
              {report.root_cause?.title || "Root Cause Analysis"}
            </h2>
            <p className="text-sm text-slate-300">{report.problem_summary}</p>
          </div>
        </div>

        <div className="mt-4 rounded-lg border border-slate-800 bg-surface-950 p-4 text-sm text-slate-200">
          {report.root_cause?.description}
        </div>
      </div>

      {/* Failure Mechanism */}
      {report.failure_mechanism?.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
          <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
            Failure Mechanism
          </h3>
          <ol className="space-y-2">
            {report.failure_mechanism.map((step, i) => (
              <li key={i} className="flex items-start gap-3 text-sm text-slate-300">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-cyan-500/20 text-xs font-semibold text-cyan-300">
                  {i + 1}
                </span>
                <span>{step}</span>
              </li>
            ))}
          </ol>
        </section>
      )}

      {/* Supporting Evidence */}
      <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
          Supporting Evidence ({report.evidence?.length ?? 0})
        </h3>
        {(!report.evidence || report.evidence.length === 0) && (
          <p className="text-sm text-slate-400">No direct supporting evidence items were attached.</p>
        )}
        <div className="space-y-2.5">
          {report.evidence?.map((ev, idx) => (
            <div
              key={idx}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-surface-950 px-4 py-3"
            >
              <div className="flex items-start gap-3">
                {ev.type === "source_code" && <FileCode2 className="mt-0.5 h-4 w-4 text-cyan-400" />}
                {ev.type === "commit" && <GitCommit className="mt-0.5 h-4 w-4 text-purple-400" />}
                {ev.type === "log" && <Terminal className="mt-0.5 h-4 w-4 text-amber-400" />}
                {(ev.type === "pull_request" || ev.type === "issue") && (
                  <GitPullRequest className="mt-0.5 h-4 w-4 text-emerald-400" />
                )}
                <div>
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-300">
                      {ev.type}
                    </span>
                    {ev.file && (
                      <span className="font-mono text-cyan-300">
                        {ev.file}
                        {ev.start_line ? `:${ev.start_line}-${ev.end_line ?? ev.start_line}` : ""}
                      </span>
                    )}
                    {ev.sha && <span className="font-mono text-purple-300">{ev.sha.slice(0, 8)}</span>}
                    {ev.number && <span className="font-mono text-emerald-300">#{ev.number}</span>}
                    {ev.agent && <span className="text-slate-500">by {ev.agent}</span>}
                  </div>
                  <p className="mt-1 text-sm text-slate-300">{ev.description}</p>
                </div>
              </div>
              {ev.file && (
                <button
                  type="button"
                  onClick={() => setViewerTarget(ev)}
                  className="rounded-md border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-300 hover:bg-cyan-500/20"
                >
                  View Code
                </button>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Suggested Fix & Verification */}
      <div className="grid gap-6 md:grid-cols-2">
        <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-emerald-300">
            <Wrench className="h-4 w-4" />
            Suggested Fix (Recommendation Only)
          </div>
          <p className="text-sm text-slate-200">
            {report.suggested_fix?.description || "Review cited files before applying changes."}
          </p>
          {report.suggested_fix?.implementation && (
            <p className="mt-2 text-xs text-slate-400">{report.suggested_fix.implementation}</p>
          )}
          {report.suggested_fix?.relevant_files && report.suggested_fix.relevant_files.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {report.suggested_fix.relevant_files.map((f) => (
                <span
                  key={f}
                  className="rounded bg-slate-800 px-2 py-0.5 font-mono text-xs text-slate-300"
                >
                  {f}
                </span>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-cyan-300">
            <CheckCircle2 className="h-4 w-4" />
            Verification Steps
          </div>
          <ul className="space-y-2 text-sm text-slate-300">
            {report.verification?.map((v, i) => (
              <li key={i} className="flex items-start gap-2">
                <span className="text-cyan-400">•</span>
                <span>{v}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {/* Confidence & Limitations */}
      <section className="rounded-xl border border-slate-800 bg-surface-900 p-5">
        <div className="mb-2 flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-amber-300">
          {report.status === "inconclusive" ? (
            <ShieldAlert className="h-4 w-4" />
          ) : (
            <AlertTriangle className="h-4 w-4" />
          )}
          Confidence Rubric & Limitations
        </div>
        {report.confidence_assessment?.rubric_note && (
          <p className="text-xs text-slate-400">{report.confidence_assessment.rubric_note}</p>
        )}
        {report.limitations?.length > 0 && (
          <ul className="mt-3 space-y-1 text-sm text-amber-200/90">
            {report.limitations.map((lim, i) => (
              <li key={i}>• {lim}</li>
            ))}
          </ul>
        )}
      </section>

      {viewerTarget?.file && (
        <CodeEvidenceViewer
          repositoryId={repositoryId}
          filePath={viewerTarget.file}
          startLine={viewerTarget.start_line}
          endLine={viewerTarget.end_line}
          agent={viewerTarget.agent}
          onClose={() => setViewerTarget(null)}
        />
      )}
    </div>
  );
}
