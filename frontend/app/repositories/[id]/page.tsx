"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { Bug, FileCode2, GitCommit, GitPullRequest, Search } from "lucide-react";
import { CodeEvidenceViewer } from "@/components/CodeEvidenceViewer";
import { StatusBadge } from "@/components/StatusBadge";
import { api } from "@/services/api";
import type {
  CommitRecord,
  DebugSession,
  IssueRecord,
  PullRequestRecord,
  Repository,
} from "@/types";

type Tab = "overview" | "commits" | "prs" | "issues" | "search" | "sessions";

function flattenTree(tree: Record<string, unknown>, prefix = ""): string[] {
  const paths: string[] = [];
  for (const [key, val] of Object.entries(tree)) {
    const full = prefix ? `${prefix}/${key}` : key;
    if (val === "file") {
      paths.push(full);
    } else if (val && typeof val === "object") {
      paths.push(...flattenTree(val as Record<string, unknown>, full));
    }
  }
  return paths;
}

export default function RepositoryDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [repo, setRepo] = useState<Repository | null>(null);
  const [commits, setCommits] = useState<CommitRecord[]>([]);
  const [prs, setPrs] = useState<PullRequestRecord[]>([]);
  const [issues, setIssues] = useState<IssueRecord[]>([]);
  const [sessions, setSessions] = useState<DebugSession[]>([]);
  const [tab, setTab] = useState<Tab>("overview");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<Array<Record<string, unknown>>>([]);
  const [viewerFile, setViewerFile] = useState<{
    path: string;
    start?: number;
    end?: number;
  } | null>(null);

  useEffect(() => {
    Promise.all([
      api.getRepository(id),
      api.getCommits(id),
      api.getPullRequests(id),
      api.getIssues(id),
      api.listSessions(id),
    ]).then(([r, c, p, i, s]) => {
      setRepo(r);
      setCommits(c);
      setPrs(p);
      setIssues(i);
      setSessions(s);
    });
  }, [id]);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;
    const res = await api.searchChunks(id, searchQuery.trim(), "hybrid");
    setSearchResults(res.results);
  };

  if (!repo) {
    return <p className="text-sm text-slate-400">Loading repository details...</p>;
  }

  const allFiles = flattenTree(repo.structure?.tree ?? {}).slice(0, 120);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-slate-800 bg-surface-900 p-6">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold text-white">{repo.name}</h1>
            <StatusBadge status={repo.index_status} />
          </div>
          <p className="mt-1 font-mono text-xs text-slate-400">{repo.url || repo.local_path}</p>
          <p className="mt-2 text-sm text-slate-300">{repo.structure?.overview}</p>
        </div>
        <Link
          href={`/debug?repositoryId=${repo.id}`}
          className="flex items-center gap-2 rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white hover:bg-cyan-500"
        >
          <Bug className="h-4 w-4" />
          Investigate Issue
        </Link>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2 text-sm">
        {(
          [
            ["overview", "Structure & Files"],
            ["commits", `Git History (${commits.length})`],
            ["prs", `Pull Requests (${prs.length})`],
            ["issues", `Issues (${issues.length})`],
            ["search", "Hybrid Code Search"],
            ["sessions", `Debug History (${sessions.length})`],
          ] as Array<[Tab, string]>
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-lg px-3 py-1.5 font-medium transition ${
              tab === key
                ? "bg-cyan-600 text-white"
                : "text-slate-400 hover:bg-slate-800 hover:text-white"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <div className="grid gap-6 md:grid-cols-2">
          <div className="space-y-4 rounded-xl border border-slate-800 bg-surface-900 p-5">
            <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
              Detected Architecture
            </h3>
            <div className="space-y-2 text-sm">
              <p>
                <span className="text-slate-400">Languages:</span>{" "}
                {Object.entries(repo.structure?.languages ?? {})
                  .map(([k, v]) => `${k} (${v})`)
                  .join(", ") || "None"}
              </p>
              <p>
                <span className="text-slate-400">Frameworks:</span>{" "}
                {repo.structure?.frameworks?.join(", ") || "None"}
              </p>
              <p>
                <span className="text-slate-400">Package Managers:</span>{" "}
                {repo.structure?.package_managers?.join(", ") || "None"}
              </p>
              <p>
                <span className="text-slate-400">Entry Points:</span>{" "}
                {repo.structure?.entry_points?.join(", ") || "None"}
              </p>
              <p>
                <span className="text-slate-400">Documentation:</span>{" "}
                {repo.structure?.documentation_files?.join(", ") || "None"}
              </p>
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-surface-900 p-5">
            <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-slate-300">
              Indexed Files ({allFiles.length})
            </h3>
            <div className="max-h-72 space-y-1 overflow-y-auto font-mono text-xs">
              {allFiles.map((f) => (
                <button
                  key={f}
                  type="button"
                  onClick={() => setViewerFile({ path: f })}
                  className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-slate-300 hover:bg-slate-800 hover:text-cyan-300"
                >
                  <FileCode2 className="h-3.5 w-3.5 shrink-0 text-slate-500" />
                  <span className="truncate">{f}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
      )}

      {tab === "commits" && (
        <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-surface-900">
          {commits.length === 0 ? (
            <p className="p-5 text-sm text-slate-400">No commits indexed.</p>
          ) : (
            commits.map((c) => (
              <div key={c.id} className="p-4">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <GitCommit className="h-4 w-4 text-purple-400" />
                    <span className="font-mono text-xs text-purple-300">{c.short_sha}</span>
                    <span className="text-sm font-medium text-white">{c.message}</span>
                  </div>
                  <span className="text-xs text-slate-400">
                    +{c.insertions} / -{c.deletions}
                  </span>
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  {c.author_name} • {c.changed_files.slice(0, 5).join(", ")}
                </p>
              </div>
            ))
          )}
        </div>
      )}

      {tab === "prs" && (
        <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-surface-900">
          {prs.length === 0 ? (
            <p className="p-5 text-sm text-slate-400">No pull requests synchronized.</p>
          ) : (
            prs.map((pr) => (
              <div key={pr.id} className="p-4">
                <div className="flex items-center gap-2">
                  <GitPullRequest className="h-4 w-4 text-emerald-400" />
                  <span className="font-mono text-xs text-emerald-300">#{pr.number}</span>
                  <span className="text-sm font-medium text-white">{pr.title}</span>
                  <StatusBadge status={pr.state} />
                </div>
                <p className="mt-1 text-xs text-slate-400">
                  by {pr.author} • {pr.changed_files.length} changed file(s)
                </p>
              </div>
            ))
          )}
        </div>
      )}

      {tab === "issues" && (
        <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-surface-900">
          {issues.length === 0 ? (
            <p className="p-5 text-sm text-slate-400">No GitHub issues synchronized.</p>
          ) : (
            issues.map((issue) => (
              <div key={issue.id} className="p-4">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-amber-300">#{issue.number}</span>
                  <span className="text-sm font-medium text-white">{issue.title}</span>
                  <StatusBadge status={issue.state} />
                </div>
                {issue.labels.length > 0 && (
                  <div className="mt-1.5 flex gap-1.5">
                    {issue.labels.map((l) => (
                      <span
                        key={l}
                        className="rounded bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300"
                      >
                        {l}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {tab === "search" && (
        <div className="space-y-4">
          <form onSubmit={handleSearch} className="flex gap-2">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search AST code chunks (e.g. validate_token or 401 unauthorized)..."
              className="flex-1 rounded-lg border border-slate-700 bg-surface-900 px-4 py-2 text-sm text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
            />
            <button
              type="submit"
              className="flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-sm font-medium text-white hover:bg-cyan-500"
            >
              <Search className="h-4 w-4" />
              Search
            </button>
          </form>
          <div className="space-y-3">
            {searchResults.map((chunk, i) => (
              <div
                key={i}
                className="rounded-xl border border-slate-800 bg-surface-900 p-4"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs text-cyan-300">
                    {String(chunk.file_path)}:{String(chunk.start_line)}-{String(chunk.end_line)} (
                    {String(chunk.symbol_name)})
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setViewerFile({
                        path: String(chunk.file_path),
                        start: Number(chunk.start_line),
                        end: Number(chunk.end_line),
                      })
                    }
                    className="rounded border border-cyan-500/30 px-2.5 py-1 text-xs text-cyan-300 hover:bg-cyan-500/10"
                  >
                    Open File
                  </button>
                </div>
                <pre className="mt-2 max-h-40 overflow-auto rounded bg-surface-950 p-3 font-mono text-xs text-slate-300">
                  {String(chunk.content ?? "")}
                </pre>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "sessions" && (
        <div className="divide-y divide-slate-800 rounded-xl border border-slate-800 bg-surface-900">
          {sessions.length === 0 ? (
            <p className="p-5 text-sm text-slate-400">No debugging sessions for this repository.</p>
          ) : (
            sessions.map((s) => (
              <Link
                key={s.id}
                href={`/debug/${s.id}`}
                className="flex items-center justify-between p-4 hover:bg-slate-800/50"
              >
                <span className="text-sm text-white">{s.query}</span>
                <StatusBadge status={s.status} />
              </Link>
            ))
          )}
        </div>
      )}

      {viewerFile && (
        <CodeEvidenceViewer
          repositoryId={repo.id}
          filePath={viewerFile.path}
          startLine={viewerFile.start}
          endLine={viewerFile.end}
          onClose={() => setViewerFile(null)}
        />
      )}
    </div>
  );
}
