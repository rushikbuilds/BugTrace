import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { RootCauseReportView } from "@/components/RootCauseReportView";
import { RegisterRepoForm } from "@/components/RegisterRepoForm";
import { StatusBadge } from "@/components/StatusBadge";
import { Navbar } from "@/components/Navbar";
import type { RootCauseReport } from "@/types";

vi.mock("@/services/api", () => ({
  API_BASE_URL: "http://localhost:8000/api/v1",
  api: {
    registerRepository: vi.fn().mockResolvedValue({
      id: "repo_123",
      name: "test-repo",
      source_type: "local",
      local_path: "/tmp/repo",
      default_branch: "main",
      index_status: "REGISTERED",
      index_message: "Registered",
      index_progress: 0,
      file_count: 0,
      chunk_count: 0,
      commit_count: 0,
      pr_count: 0,
      issue_count: 0,
      structure: {
        languages: {},
        frameworks: [],
        package_managers: [],
        dependencies: [],
        entry_points: [],
        source_directories: [],
        test_directories: [],
        config_files: [],
        build_scripts: [],
        api_routes: [],
        db_models: [],
        documentation_files: [],
        tree: {},
        overview: "",
      },
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    }),
    getFileContent: vi.fn().mockResolvedValue({
      repository_id: "repo_123",
      file_path: "backend/auth.py",
      language: "python",
      total_lines: 20,
      start_line: 1,
      end_line: 3,
      content: "def validate_token(t):\n    return t['id']",
    }),
  },
}));

describe("RootCauseReportView", () => {
  const sampleReport: RootCauseReport = {
    status: "conclusive",
    problem_summary: "Login endpoint returns HTTP 500",
    root_cause: {
      title: "Missing null check in validate_token",
      description: "User dict is accessed before verifying None.",
      confidence: 0.85,
    },
    failure_mechanism: ["Token expired", "validate_token returns None"],
    evidence: [
      {
        type: "source_code",
        file: "backend/auth.py",
        start_line: 2,
        end_line: 2,
        description: "Direct subscript without guard",
        agent: "code_search",
        is_direct: true,
      },
    ],
    contributing_factors: ["No regression test"],
    suggested_fix: {
      description: "Check if user is None before indexing.",
      relevant_files: ["backend/auth.py"],
    },
    verification: ["Test expired token"],
    confidence_assessment: {
      score: 0.85,
      evidence_strength: "high",
      rubric_note: "Derived from source and log correlation",
    },
    limitations: [],
  };

  it("renders root cause sections and opens code evidence viewer", async () => {
    render(<RootCauseReportView repositoryId="repo_123" report={sampleReport} />);

    expect(screen.getByText("Missing null check in validate_token")).toBeInTheDocument();
    expect(screen.getByText("85%")).toBeInTheDocument();
    expect(screen.getByText("Check if user is None before indexing.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "View Code" }));

    await waitFor(() => {
      expect(screen.getByText(/def validate_token/)).toBeInTheDocument();
    });
  });
});

describe("RegisterRepoForm", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("submits local repository registration", async () => {
    const onRegistered = vi.fn();
    render(<RegisterRepoForm onRegistered={onRegistered} />);

    const pathInput = screen.getByPlaceholderText(/C:\\path\\to\\repository/i);
    fireEvent.change(pathInput, { target: { value: "/tmp/repo" } });
    fireEvent.click(screen.getByRole("button", { name: "Register Repository" }));

    await waitFor(() => {
      expect(onRegistered).toHaveBeenCalledTimes(1);
    });
  });
});

describe("StatusBadge and Navbar", () => {
  it("renders status badges and navigation links", () => {
    render(
      <div>
        <Navbar />
        <StatusBadge status="READY" />
        <StatusBadge status="inconclusive" />
      </div>
    );
    expect(screen.getByText("AI Root Cause Analyzer")).toBeInTheDocument();
    expect(screen.getByText("Read-Only Safe Mode")).toBeInTheDocument();
    expect(screen.getByText("READY")).toBeInTheDocument();
    expect(screen.getByText("inconclusive")).toBeInTheDocument();
  });
});
