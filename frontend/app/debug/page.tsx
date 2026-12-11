"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Bug, Upload } from "lucide-react";
import { api } from "@/services/api";
import type { Repository } from "@/types";

function NewDebugForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const initialRepoId = searchParams.get("repositoryId") ?? "";

  const [repos, setRepos] = useState<Repository[]>([]);
  const [repositoryId, setRepositoryId] = useState(initialRepoId);
  const [query, setQuery] = useState("");
  const [logText, setLogText] = useState("");
  const [logFile, setLogFile] = useState<File | null>(null);
  const [includeGit, setIncludeGit] = useState(true);
  const [includeGithub, setIncludeGithub] = useState(true);
  const [includeDocs, setIncludeDocs] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listRepositories().then((list) => {
      setRepos(list);
      if (!initialRepoId && list.length > 0) {
        setRepositoryId(list[0].id);
      }
    });
  }, [initialRepoId]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!repositoryId) {
      setError("Please register and select a repository first.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      let combinedLogs = logText.trim();
      if (logFile) {
        const fileText = await logFile.text();
        combinedLogs = combinedLogs ? `${combinedLogs}\n${fileText}` : fileText;
      }
      const res = await api.createDebugSession({
        repository_id: repositoryId,
        query: query.trim(),
        inline_log_text: combinedLogs || undefined,
        investigation_options: {
          include_git_history: includeGit,
          include_github_data: includeGithub,
          include_documentation: includeDocs,
        },
      });
      router.push(`/debug/${res.session_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start investigation");
      setSubmitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Start Root Cause Investigation</h1>
        <p className="mt-1 text-sm text-slate-400">
          Describe the bug or failure and optionally attach runtime logs or stack traces.
        </p>
      </div>

      <form
        onSubmit={handleSubmit}
        className="space-y-5 rounded-xl border border-slate-800 bg-surface-900 p-6"
      >
        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-300">
            Target Repository
          </label>
          <select
            value={repositoryId}
            onChange={(e) => setRepositoryId(e.target.value)}
            required
            className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white focus:border-cyan-500 focus:outline-none"
          >
            <option value="">Select a registered repository...</option>
            {repos.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name} ({r.index_status})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1.5 block text-xs font-medium text-slate-300">
            Problem Description
          </label>
          <textarea
            required
            rows={4}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. Why is the authentication API returning HTTP 500 when validating expired tokens?"
            className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div>
          <div className="mb-1.5 flex items-center justify-between">
            <label className="text-xs font-medium text-slate-300">
              Diagnostic Logs / Stack Trace (Optional)
            </label>
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-cyan-400 hover:text-cyan-300">
              <Upload className="h-3.5 w-3.5" />
              {logFile ? logFile.name : "Upload .log / .txt"}
              <input
                type="file"
                accept=".log,.txt,.json"
                className="hidden"
                onChange={(e) => setLogFile(e.target.files?.[0] ?? null)}
              />
            </label>
          </div>
          <textarea
            rows={5}
            value={logText}
            onChange={(e) => setLogText(e.target.value)}
            placeholder="Paste stack traces, JSON logs, or terminal output..."
            className="w-full rounded-lg border border-slate-700 bg-surface-950 px-3 py-2 font-mono text-xs text-slate-200 placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap gap-5 border-t border-slate-800 pt-4 text-xs text-slate-300">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={includeGit}
              onChange={(e) => setIncludeGit(e.target.checked)}
            />
            Include Git Commit History
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={includeGithub}
              onChange={(e) => setIncludeGithub(e.target.checked)}
            />
            Include GitHub PRs & Issues
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={includeDocs}
              onChange={(e) => setIncludeDocs(e.target.checked)}
            />
            Include Repository Docs
          </label>
        </div>

        {error && <p className="text-sm text-rose-400">{error}</p>}

        <button
          type="submit"
          disabled={submitting}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50"
        >
          <Bug className="h-4 w-4" />
          {submitting ? "Launching Multi-Agent Workflow..." : "Run Root Cause Analysis"}
        </button>
      </form>
    </div>
  );
}

export default function NewDebugPage() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Loading...</p>}>
      <NewDebugForm />
    </Suspense>
  );
}
