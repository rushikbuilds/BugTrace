"use client";

import { useEffect, useState } from "react";
import { FileCode2, X } from "lucide-react";
import { api } from "@/services/api";
import type { FileContentResponse } from "@/types";

interface CodeEvidenceViewerProps {
  repositoryId: string;
  filePath: string;
  startLine?: number | null;
  endLine?: number | null;
  agent?: string;
  onClose: () => void;
}

export function CodeEvidenceViewer({
  repositoryId,
  filePath,
  startLine,
  endLine,
  agent,
  onClose,
}: CodeEvidenceViewerProps) {
  const [data, setData] = useState<FileContentResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const viewStart = Math.max(1, (startLine ?? 1) - 15);
    const viewEnd = (endLine ?? startLine ?? 1) + 45;

    api
      .getFileContent(repositoryId, filePath, viewStart, viewEnd)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load file");
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [repositoryId, filePath, startLine, endLine]);

  const lines = data ? data.content.split("\n") : [];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-surface-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <FileCode2 className="h-5 w-5 text-cyan-400" />
            <div>
              <h3 className="font-mono text-sm font-semibold text-slate-100">{filePath}</h3>
              <p className="text-xs text-slate-400">
                {startLine ? `Highlighted lines ${startLine}-${endLine ?? startLine}` : "Read-only preview"}
                {agent ? ` • Cited by ${agent}` : ""}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close code viewer"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="flex-1 overflow-auto bg-surface-950 p-4 font-mono text-xs leading-relaxed">
          {loading && <p className="text-slate-400">Loading source file...</p>}
          {error && <p className="text-rose-400">{error}</p>}
          {!loading && !error && data && (
            <table className="w-full border-collapse">
              <tbody>
                {lines.map((lineText, idx) => {
                  const lineNum = data.start_line + idx;
                  const isHighlighted =
                    startLine != null &&
                    lineNum >= startLine &&
                    lineNum <= (endLine ?? startLine);
                  return (
                    <tr
                      key={lineNum}
                      className={
                        isHighlighted
                          ? "bg-amber-500/15 text-amber-100"
                          : "text-slate-300 hover:bg-slate-900/70"
                      }
                    >
                      <td className="w-12 select-none pr-4 text-right text-slate-500">
                        {lineNum}
                      </td>
                      <td className="whitespace-pre">{lineText || " "}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
