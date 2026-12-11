"""Shared LangGraph DebugState definition (Section 6.2)."""

from __future__ import annotations

from typing import Any, TypedDict


class DebugState(TypedDict, total=False):
    session_id: str
    repository_id: str

    user_query: str
    log_inputs: list[dict[str, Any]]
    investigation_options: dict[str, Any]

    problem_summary: str
    query_classification: dict[str, Any]
    investigation_plan: list[dict[str, str]]

    active_agents: list[str]
    agent_findings: dict[str, dict[str, Any]]

    retrieved_code: list[dict[str, Any]]
    commit_evidence: list[dict[str, Any]]
    log_evidence: list[dict[str, Any]]
    github_evidence: list[dict[str, Any]]

    evidence_gaps: list[str]
    follow_up_tasks: list[dict[str, str]]
    sufficient_evidence: bool

    root_cause_candidates: list[dict[str, Any]]
    final_report: dict[str, Any]

    iteration_count: int
    max_iterations: int
    token_usage: dict[str, int]
    errors: list[str]
