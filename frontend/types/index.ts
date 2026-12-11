export type IndexStatus =
  | "REGISTERED"
  | "CLONING"
  | "SCANNING"
  | "PARSING"
  | "EMBEDDING"
  | "SYNCING_GITHUB"
  | "VALIDATING"
  | "READY"
  | "FAILED";

export interface RepositoryStructure {
  languages: Record<string, number>;
  frameworks: string[];
  package_managers: string[];
  dependencies: string[];
  entry_points: string[];
  source_directories: string[];
  test_directories: string[];
  config_files: string[];
  build_scripts: string[];
  api_routes: string[];
  db_models: string[];
  documentation_files: string[];
  tree: Record<string, unknown>;
  overview: string;
}

export interface Repository {
  id: string;
  name: string;
  source_type: "local" | "remote";
  url?: string | null;
  owner?: string | null;
  repo_name?: string | null;
  local_path: string;
  default_branch: string;
  indexed_commit?: string | null;
  index_status: IndexStatus;
  index_message: string;
  index_progress: number;
  file_count: number;
  chunk_count: number;
  commit_count: number;
  pr_count: number;
  issue_count: number;
  structure: RepositoryStructure;
  last_synced_at?: string | null;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CommitRecord {
  id: string;
  sha: string;
  short_sha: string;
  message: string;
  author_name: string;
  timestamp: string;
  changed_files: string[];
  insertions: number;
  deletions: number;
}

export interface PullRequestRecord {
  id: string;
  number: number;
  title: string;
  description: string;
  author: string;
  state: string;
  base_branch: string;
  head_branch: string;
  changed_files: string[];
  merged_commit_sha?: string | null;
  comments: Array<{ author: string; body: string }>;
  review_comments: Array<{ author: string; path: string; body: string }>;
}

export interface IssueRecord {
  id: string;
  number: number;
  title: string;
  description: string;
  labels: string[];
  state: string;
  author: string;
  comments: Array<{ author: string; body: string }>;
}

export interface EvidenceItem {
  type: "source_code" | "log" | "commit" | "pull_request" | "issue" | "documentation";
  file?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  reference?: string | null;
  sha?: string | null;
  number?: number | null;
  description: string;
  agent: string;
  is_direct: boolean;
}

export interface RootCauseReport {
  status: "conclusive" | "inconclusive";
  problem_summary: string;
  root_cause: {
    title: string;
    description: string;
    confidence: number;
  };
  failure_mechanism: string[];
  evidence: EvidenceItem[];
  contributing_factors: string[];
  suggested_fix: {
    description?: string;
    relevant_files?: string[];
    implementation?: string;
    code_snippet?: string;
  };
  verification: string[];
  confidence_assessment: {
    score?: number;
    evidence_strength?: string;
    direct_source_refs?: number;
    log_refs?: number;
    commit_refs?: number;
    github_refs?: number;
    contradictions_detected?: number;
    rubric_note?: string;
    unverified_assumptions?: string[];
    alternative_explanations?: string[];
  };
  limitations: string[];
  indexed_commit?: string | null;
  token_usage?: Record<string, number>;
}

export interface DebugEvent {
  event: string;
  session_id?: string;
  message: string;
  timestamp: string;
  agent?: string;
  tool?: string;
  ok?: boolean;
  [key: string]: unknown;
}

export interface DebugSession {
  id: string;
  repository_id: string;
  query: string;
  status: "created" | "running" | "completed" | "inconclusive" | "failed";
  log_ids: string[];
  investigation_options: Record<string, unknown>;
  events: DebugEvent[];
  agent_findings: Record<string, unknown>;
  final_report?: RootCauseReport | null;
  token_usage: Record<string, number>;
  error_message?: string | null;
  created_at: string;
  updated_at: string;
}

export interface FileContentResponse {
  repository_id: string;
  file_path: string;
  language: string;
  total_lines: number;
  start_line: number;
  end_line: number;
  content: string;
}
