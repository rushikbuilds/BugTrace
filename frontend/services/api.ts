import type {
  CommitRecord,
  DebugSession,
  FileContentResponse,
  IssueRecord,
  PullRequestRecord,
  Repository,
} from "@/types";

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  listRepositories: () => apiFetch<Repository[]>("/repositories"),

  getRepository: (id: string) => apiFetch<Repository>(`/repositories/${id}`),

  registerRepository: (payload: {
    name?: string;
    source_type: "local" | "remote";
    local_path?: string;
    url?: string;
    auto_index?: boolean;
  }) =>
    apiFetch<Repository>("/repositories", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  deleteRepository: (id: string) =>
    apiFetch<{ deleted: boolean }>(`/repositories/${id}`, { method: "DELETE" }),

  startIndexing: (id: string, incremental = true) =>
    apiFetch<{ repository_id: string; job_id: string; message: string }>(
      `/repositories/${id}/index?incremental=${incremental}`,
      { method: "POST" }
    ),

  syncRepository: (id: string) =>
    apiFetch<Repository>(`/repositories/${id}/sync`, { method: "POST" }),

  getCommits: (id: string) => apiFetch<CommitRecord[]>(`/repositories/${id}/commits`),

  getPullRequests: (id: string) =>
    apiFetch<PullRequestRecord[]>(`/repositories/${id}/pull-requests`),

  getIssues: (id: string) => apiFetch<IssueRecord[]>(`/repositories/${id}/issues`),

  getFileContent: (id: string, filePath: string, startLine = 1, endLine?: number) => {
    const params = new URLSearchParams({ path: filePath, start_line: String(startLine) });
    if (endLine) params.set("end_line", String(endLine));
    return apiFetch<FileContentResponse>(`/repositories/${id}/files?${params.toString()}`);
  },

  searchChunks: (id: string, query: string, mode: "hybrid" | "semantic" | "keyword" = "hybrid") =>
    apiFetch<{ results: Array<Record<string, unknown>> }>(`/repositories/${id}/search`, {
      method: "POST",
      body: JSON.stringify({ query, mode, limit: 12 }),
    }),

  listSessions: (repositoryId?: string) => {
    const q = repositoryId ? `?repository_id=${encodeURIComponent(repositoryId)}` : "";
    return apiFetch<DebugSession[]>(`/debug/sessions${q}`);
  },

  createDebugSession: (payload: {
    repository_id: string;
    query: string;
    inline_log_text?: string;
    investigation_options?: {
      include_git_history: boolean;
      include_github_data: boolean;
      include_documentation: boolean;
    };
  }) =>
    apiFetch<{ session_id: string; status: string; message: string }>("/debug/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getDebugSession: (sessionId: string) => apiFetch<DebugSession>(`/debug/sessions/${sessionId}`),

  uploadSessionLogFile: (sessionId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch<{ log_id: string; filename: string }>(
      `/debug/sessions/${sessionId}/logs`,
      { method: "POST", body: fd }
    );
  },
};
