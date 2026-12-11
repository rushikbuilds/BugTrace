"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Bug,
  ExternalLink,
  GitBranch,
  Play,
  RefreshCw,
  Trash2,
} from "lucide-react";
import { RegisterRepoForm } from "@/components/RegisterRepoForm";
import { StatusBadge } from "@/components/StatusBadge";
import { api } from "@/services/api";
import type { DebugSession, Repository } from "@/types";

export default function DashboardPage() {
  const [repos, setRepos] = useState<Repository[]>([]);
  const [sessions, setSessions] = useState<DebugSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = async () => {
    try {
      const [repoList, sessionList] = await Promise.all([
        api.listRepositories(),
        api.listSessions(),
      ]);
      setRepos(repoList);
      setSessions(sessionList);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to connect to backend API");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
    const timer = setInterval(loadData, 4000);
    return () => clearInterval(timer);
  }, []);

  const handleIndex = async (id: string) => {
    await api.startIndexing(id, true);
    loadData();
  };

  const handleDelete = async (id: string) => {
    await api.deleteRepository(id);
    loadData();
  };

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">
          Repository Root Cause Workbench
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Register local or GitHub repositories, build AST-aware Qdrant indexes, and launch multi-agent investigations.
        </p>
      </div>

      <RegisterRepoForm onRegistered={() => loadData()} />

      {error && (
        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">
          {error}
        </div>
      )}

      {/* Registered Repositories */}
      <section className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-white">
            Registered Repositories ({repos.length})
          </h2>
          <button
            type="button"
            onClick={loadData}
            className="flex items-center gap-1.5 rounded-md border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>

        {loading ? (
          <p className="text-sm text-slate-400">Loading repositories...</p>
        ) : repos.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-800 p-8 text-center text-sm text-slate-400">
            No repositories registered yet. Register a local path or GitHub repository above.
          </div>
        ) : (
          <div className="grid gap-4 lg:grid-cols-2">
            {repos.map((repo) => (
              <div
                key={repo.id}
                className="flex flex-col justify-between rounded-xl border border-slate-800 bg-surface-900 p-5"
              >
                <div>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <Link
                        href={`/repositories/${repo.id}`}
                        className="text-base font-semibold text-white hover:text-cyan-400"
                      >
                        {repo.name}
                      </Link>
                      <p className="mt-0.5 font-mono text-xs text-slate-400">
                        {repo.url || repo.local_path}
                      </p>
                    </div>
                    <StatusBadge status={repo.index_status} />
                  </div>

                  {/* Progress Bar */}
                  <div className="mt-3">
                    <div className="flex justify-between text-xs text-slate-400">
                      <span>{repo.index_message}</span>
                      <span>{Math.round(repo.index_progress * 100)}%</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className="h-full bg-cyan-500 transition-all"
                        style={{ width: `${Math.round(repo.index_progress * 100)}%` }}
                      />
                    </div>
                  </div>

                  {/* Metrics Grid */}
                  <div className="mt-4 grid grid-cols-5 gap-2 rounded-lg border border-slate-800 bg-surface-950 p-3 text-center">
                    <div>
                      <div className="text-sm font-semibold text-white">{repo.file_count}</div>
                      <div className="text-[11px] text-slate-400">Files</div>
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-white">{repo.chunk_count}</div>
                      <div className="text-[11px] text-slate-400">Chunks</div>
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-white">{repo.commit_count}</div>
                      <div className="text-[11px] text-slate-400">Commits</div>
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-white">{repo.pr_count}</div>
                      <div className="text-[11px] text-slate-400">PRs</div>
                    </div>
                    <div>
                      <div className="text-sm font-semibold text-white">{repo.issue_count}</div>
                      <div className="text-[11px] text-slate-400">Issues</div>
                    </div>
                  </div>

                  {repo.indexed_commit && (
                    <p className="mt-2.5 flex items-center gap-1.5 font-mono text-xs text-slate-400">
                      <GitBranch className="h-3.5 w-3.5" />
                      {repo.default_branch} @ {repo.indexed_commit.slice(0, 8)}
                    </p>
                  )}
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => handleIndex(repo.id)}
                      className="flex items-center gap-1 rounded-md border border-slate-700 bg-surface-950 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                    >
                      <Play className="h-3 w-3 text-cyan-400" />
                      Index
                    </button>
                    <Link
                      href={`/repositories/${repo.id}`}
                      className="flex items-center gap-1 rounded-md border border-slate-700 bg-surface-950 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                    >
                      <ExternalLink className="h-3 w-3" />
                      Inspect
                    </Link>
                    <Link
                      href={`/debug?repositoryId=${repo.id}`}
                      className="flex items-center gap-1 rounded-md bg-cyan-600/20 px-2.5 py-1 text-xs font-medium text-cyan-300 hover:bg-cyan-600/30"
                    >
                      <Bug className="h-3 w-3" />
                      Debug
                    </Link>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleDelete(repo.id)}
                    aria-label={`Delete ${repo.name}`}
                    className="rounded-md p-1.5 text-slate-500 hover:bg-rose-500/10 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Recent Debugging Sessions */}
      <section className="space-y-3">
        <h2 className="text-lg font-semibold text-white">
          Recent Debugging Sessions ({sessions.length})
        </h2>
        {sessions.length === 0 ? (
          <p className="text-sm text-slate-400">No debugging investigations run yet.</p>
        ) : (
          <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-surface-900">
            {sessions.slice(0, 10).map((s) => (
              <Link
                key={s.id}
                href={`/debug/${s.id}`}
                className="flex flex-wrap items-center justify-between gap-4 px-5 py-3.5 transition hover:bg-slate-800/50"
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-medium text-white">{s.query}</p>
                  <p className="mt-0.5 font-mono text-xs text-slate-400">
                    {s.id} • repo {s.repository_id}
                  </p>
                </div>
                <StatusBadge status={s.status} />
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
