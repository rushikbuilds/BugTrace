"""Orchestrator Agent: query understanding, planning, evidence evaluation, and report synthesis."""

from __future__ import annotations

import logging
from typing import Any

from app.agents.base import SHARED_SAFETY_PREAMBLE
from app.core.security import wrap_untrusted_content
from app.integrations.grok.client import GrokLLMService, TokenUsage
from app.models.domain import AgentFinding, EvidenceItem, RootCauseReport

logger = logging.getLogger(__name__)


def compute_confidence_rubric(
    findings: dict[str, AgentFinding],
    contradictions: list[str],
) -> tuple[float, str, dict[str, Any]]:
    """
    Documented deterministic evidence-assessment rubric (Section 12.2).
    Never invents confidence arbitrarily; derives it from corroborated direct evidence.
    """
    valid_findings = [f for f in findings.values() if not f.error]
    all_evidence = [ev for f in valid_findings for ev in f.evidence]
    source_ev = [e for e in all_evidence if e.type == "source_code" and e.file]
    log_ev = [e for e in all_evidence if e.type == "log"]
    commit_ev = [e for e in all_evidence if e.type == "commit"]
    gh_ev = [e for e in all_evidence if e.type in {"pull_request", "issue"}]

    score = 0.10
    if source_ev:
        score += 0.30
    if len(source_ev) >= 2:
        score += 0.10
    if log_ev:
        score += 0.20
    if commit_ev:
        score += 0.15
    if gh_ev:
        score += 0.10
    if len([f for f in valid_findings if f.evidence]) >= 2:
        score += 0.10

    if contradictions:
        score -= min(0.25, 0.12 * len(contradictions))

    score = round(max(0.05, min(0.95, score)), 2)

    if score >= 0.75:
        strength = "high"
    elif score >= 0.45:
        strength = "moderate"
    else:
        strength = "low"

    breakdown = {
        "score": score,
        "evidence_strength": strength,
        "direct_source_refs": len(source_ev),
        "log_refs": len(log_ev),
        "commit_refs": len(commit_ev),
        "github_refs": len(gh_ev),
        "contradictions_detected": len(contradictions),
        "rubric_note": (
            "Derived from direct source-code, runtime log, commit diff, and GitHub evidence corroboration."
        ),
    }
    return score, strength, breakdown


def aggregate_findings(
    findings: dict[str, AgentFinding],
) -> tuple[list[EvidenceItem], list[str], list[str], list[str]]:
    """
    Aggregate and deduplicate evidence across agents, separate observations from hypotheses,
    and flag potential contradictions.
    """
    seen_keys: set[tuple[Any, ...]] = set()
    deduped_evidence: list[EvidenceItem] = []
    observations: list[str] = []
    hypotheses: list[str] = []
    contradictions: list[str] = []

    # Priority order from Section 12.3: source/log first, then commits, then PR/issues
    priority = {"source_code": 1, "log": 2, "commit": 3, "pull_request": 4, "issue": 5, "documentation": 6}

    for agent_name, finding in findings.items():
        if finding.error:
            contradictions.append(f"Agent '{agent_name}' failed: {finding.error}")
            continue
        for obs in finding.observations:
            if obs not in observations:
                observations.append(obs)
        for hyp in finding.hypotheses:
            if hyp not in hypotheses:
                hypotheses.append(hyp)
        for ev in finding.evidence:
            key = (ev.type, ev.file, ev.start_line, ev.end_line, ev.sha, ev.number, ev.description[:80])
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_evidence.append(ev)

    deduped_evidence.sort(key=lambda e: priority.get(e.type, 99))

    # Detect if agents reference completely disjoint files with high confidence
    agent_files: dict[str, set[str]] = {}
    for agent_name, finding in findings.items():
        files = {e.file for e in finding.evidence if e.file}
        if files and finding.confidence >= 0.6:
            agent_files[agent_name] = files
    if len(agent_files) >= 2:
        names = list(agent_files.keys())
        base_set = agent_files[names[0]]
        for other in names[1:]:
            if not (base_set & agent_files[other]) and other != "commit_history":
                contradictions.append(
                    f"Agents '{names[0]}' and '{other}' highlighted non-overlapping source files."
                )

    return deduped_evidence, observations, hypotheses, contradictions


class OrchestratorAgent:
    """Supervisor orchestrator coordinating task planning, gap checks, and synthesis."""

    def __init__(self, llm_service: GrokLLMService) -> None:
        self.llm_service = llm_service

    async def understand_query(
        self,
        user_query: str,
        has_logs: bool,
        repo_overview: str,
    ) -> tuple[dict[str, Any], TokenUsage]:
        if not self.llm_service.is_configured:
            lower = user_query.lower()
            suspected_regression = any(
                k in lower for k in ("recent", "commit", "after update", "regression", "broke", "yesterday", "deploy")
            )
            return {
                "problem_summary": user_query.strip()[:300],
                "has_stack_trace_or_logs": has_logs or ("traceback" in lower or "error:" in lower or "exception" in lower),
                "suspected_regression": suspected_regression,
                "needs_historical_issues": True,
            }, TokenUsage()

        system_prompt = (
            f"{SHARED_SAFETY_PREAMBLE}\n"
            "Classify the debugging query and summarize the problem in JSON.\n"
            'Return JSON: {"problem_summary": "...", "has_stack_trace_or_logs": bool, '
            '"suspected_regression": bool, "needs_historical_issues": bool}'
        )
        user_prompt = (
            f"Repository overview: {repo_overview}\n"
            f"Has uploaded logs: {has_logs}\n"
            f"User query:\n{wrap_untrusted_content('user_query', user_query, 2000)}"
        )
        try:
            res = await self.llm_service.complete_json(
                system_prompt, user_prompt, reasoning_effort="low", max_tokens=500
            )
            parsed = res.parsed_json or {}
            parsed.setdefault("problem_summary", user_query.strip()[:300])
            parsed.setdefault("has_stack_trace_or_logs", has_logs)
            parsed.setdefault("suspected_regression", True)
            parsed.setdefault("needs_historical_issues", True)
            return parsed, res.token_usage
        except Exception as exc:
            logger.warning("Query understanding fell back due to error: %s", exc)
            return {
                "problem_summary": user_query.strip()[:300],
                "has_stack_trace_or_logs": has_logs,
                "suspected_regression": True,
                "needs_historical_issues": True,
            }, TokenUsage()

    async def plan_investigation(
        self,
        user_query: str,
        problem_summary: str,
        has_logs: bool,
        options: dict[str, Any],
        evidence_gaps: list[str],
        iteration_count: int,
    ) -> tuple[list[dict[str, str]], TokenUsage]:
        """Select only the agents required for this round (conditional routing)."""
        include_git = options.get("include_git_history", True)
        include_gh = options.get("include_github_data", True)

        if not self.llm_service.is_configured:
            tasks = [
                {
                    "agent": "code_search",
                    "task": f"Inspect source code relevant to: {problem_summary}"
                    + (f" Focus on gaps: {'; '.join(evidence_gaps)}" if evidence_gaps else ""),
                }
            ]
            if has_logs and iteration_count == 0:
                tasks.append(
                    {
                        "agent": "logs_analyzer",
                        "task": "Extract stack traces, exceptions, and correlate failing frames with repository code.",
                    }
                )
            if include_git:
                tasks.append(
                    {
                        "agent": "commit_history",
                        "task": f"Check recent commits and diffs related to: {problem_summary}",
                    }
                )
            if include_gh and iteration_count == 0:
                tasks.append(
                    {
                        "agent": "pr_issues",
                        "task": f"Search GitHub issues and PR discussions related to: {problem_summary}",
                    }
                )
            return tasks, TokenUsage()

        system_prompt = (
            f"{SHARED_SAFETY_PREAMBLE}\n"
            "You are the Investigation Orchestrator. Choose which specialized agents to run "
            "and write focused tasks for each. Available agents:\n"
            "- code_search: Source code, symbols, execution paths, and repository docs.\n"
            "- commit_history: Git commit history and diffs (only if include_git_history is true).\n"
            "- logs_analyzer: Runtime logs and stack traces (only if logs or stack traces are present).\n"
            "- pr_issues: GitHub PRs, issues, and review comments (only if include_github_data is true).\n"
            "Do NOT invoke unnecessary agents. Return JSON:\n"
            '{"investigation_tasks": [{"agent": "code_search", "task": "..."}]}'
        )
        user_prompt = (
            f"Problem summary: {problem_summary}\n"
            f"Iteration: {iteration_count + 1}\n"
            f"Has logs: {has_logs}\n"
            f"Options: include_git_history={include_git}, include_github_data={include_gh}\n"
            f"Previous evidence gaps: {evidence_gaps}\n"
            f"User query:\n{wrap_untrusted_content('user_query', user_query, 1500)}"
        )
        try:
            res = await self.llm_service.complete_json(
                system_prompt, user_prompt, reasoning_effort="medium", max_tokens=800
            )
            tasks = (res.parsed_json or {}).get("investigation_tasks") or []
            allowed = {"code_search"}
            if has_logs:
                allowed.add("logs_analyzer")
            if include_git:
                allowed.add("commit_history")
            if include_gh:
                allowed.add("pr_issues")
            valid_tasks = [
                {"agent": t["agent"], "task": str(t.get("task", problem_summary))}
                for t in tasks
                if isinstance(t, dict) and t.get("agent") in allowed
            ]
            if not valid_tasks:
                valid_tasks = [{"agent": "code_search", "task": problem_summary}]
            return valid_tasks, res.token_usage
        except Exception as exc:
            logger.warning("Planning fell back due to error: %s", exc)
            return [{"agent": "code_search", "task": problem_summary}], TokenUsage()

    async def evaluate_evidence(
        self,
        problem_summary: str,
        findings: dict[str, AgentFinding],
        iteration_count: int,
        max_iterations: int,
    ) -> tuple[bool, list[str], TokenUsage]:
        """Decide if evidence is sufficient or if another targeted investigation round is needed."""
        deduped, _, _, _ = aggregate_findings(findings)
        has_source = any(e.type == "source_code" and e.file for e in deduped)

        if iteration_count + 1 >= max_iterations:
            return True, [], TokenUsage()

        if not self.llm_service.is_configured:
            if has_source or len(deduped) >= 2:
                return True, [], TokenUsage()
            return False, ["Insufficient direct source code references located yet."], TokenUsage()

        system_prompt = (
            f"{SHARED_SAFETY_PREAMBLE}\n"
            "Evaluate whether collected findings provide sufficient direct evidence to "
            "explain the root cause OR determine the investigation is inconclusive.\n"
            'Return JSON: {"sufficient": bool, "evidence_gaps": ["..."]}'
        )
        findings_summary = {
            k: {
                "finding": v.finding,
                "evidence_count": len(v.evidence),
                "confidence": v.confidence,
                "error": v.error,
            }
            for k, v in findings.items()
        }
        user_prompt = (
            f"Problem: {problem_summary}\n"
            f"Iteration {iteration_count + 1}/{max_iterations}\n"
            f"Findings summary: {findings_summary}"
        )
        try:
            res = await self.llm_service.complete_json(
                system_prompt, user_prompt, reasoning_effort="high", max_tokens=600
            )
            data = res.parsed_json or {}
            sufficient = bool(data.get("sufficient", has_source))
            gaps = [str(g) for g in (data.get("evidence_gaps") or [])]
            return sufficient, gaps, res.token_usage
        except Exception:
            return True, [], TokenUsage()

    async def synthesize_report(
        self,
        user_query: str,
        problem_summary: str,
        indexed_commit: str | None,
        findings: dict[str, AgentFinding],
        total_usage: TokenUsage,
    ) -> tuple[RootCauseReport, TokenUsage]:
        deduped_evidence, observations, hypotheses, contradictions = aggregate_findings(findings)
        confidence, _strength, rubric_breakdown = compute_confidence_rubric(findings, contradictions)

        has_direct_code_or_log = any(
            e.type in {"source_code", "log"} and e.is_direct for e in deduped_evidence
        )
        is_inconclusive = not deduped_evidence or (confidence < 0.30 and not has_direct_code_or_log)

        if not self.llm_service.is_configured:
            status = "inconclusive" if is_inconclusive else "conclusive"
            if is_inconclusive:
                rc_title = "Inconclusive: Insufficient repository evidence"
                rc_desc = (
                    "The automated agents could not gather enough direct source-code, log, or "
                    "commit evidence to establish a definitive root cause."
                )
            else:
                lead = next(
                    (f for f in findings.values() if f.evidence and not f.error),
                    None,
                )
                rc_title = lead.finding[:120] if lead else "Candidate defect identified"
                rc_desc = lead.reasoning or lead.finding if lead else problem_summary

            limitations = list(contradictions)
            limitations.append(
                "Grok LLM API key (XAI_API_KEY) is not configured; report synthesized using deterministic tool-evidence heuristic."
            )
            if is_inconclusive:
                limitations.append("Provide stack traces, failing endpoint details, or exact error logs to narrow down the defect.")

            report = RootCauseReport(
                status=status,
                problem_summary=problem_summary,
                root_cause={
                    "title": rc_title,
                    "description": rc_desc,
                    "confidence": confidence,
                },
                failure_mechanism=observations[:6] or ["Insufficient runtime trace to reconstruct exact execution chain."],
                evidence=deduped_evidence[:20],
                contributing_factors=hypotheses[:5],
                suggested_fix={
                    "description": (
                        "Inspect the referenced files and add defensive validation/error handling where indicated."
                        if not is_inconclusive
                        else "Gather additional diagnostic logs or reproduction steps before applying changes."
                    ),
                    "relevant_files": sorted({e.file for e in deduped_evidence if e.file})[:10],
                    "implementation": "Review cited line ranges and introduce explicit guard checks and regression tests.",
                },
                verification=[
                    "Reproduce the reported failure with a unit or integration test.",
                    "Verify the fix resolves the error without breaking existing tests.",
                ],
                confidence_assessment={
                    **rubric_breakdown,
                    "alternative_explanations": hypotheses[:3],
                },
                limitations=limitations,
                indexed_commit=indexed_commit,
                token_usage=total_usage.to_dict(),
            )
            return report, TokenUsage()

        system_prompt = (
            f"{SHARED_SAFETY_PREAMBLE}\n"
            "Synthesize an evidence-backed Root Cause Report as a single JSON object.\n"
            "If evidence is insufficient to prove a root cause, set status to 'inconclusive'.\n"
            "Do NOT invent line numbers or commit SHAs not present in the supplied findings.\n"
            "Return JSON with keys:\n"
            '{\n'
            '  "status": "conclusive" | "inconclusive",\n'
            '  "problem_summary": "...",\n'
            '  "root_cause": {"title": "...", "description": "..."},\n'
            '  "failure_mechanism": ["step 1", "step 2"],\n'
            '  "contributing_factors": ["..."],\n'
            '  "suggested_fix": {"description": "...", "relevant_files": ["..."], "implementation": "...", "code_snippet": "..."},\n'
            '  "verification": ["test case 1", "test case 2"],\n'
            '  "unverified_assumptions": ["..."],\n'
            '  "alternative_explanations": ["..."],\n'
            '  "limitations": ["..."]\n'
            '}'
        )
        serialized_findings = {
            name: f.model_dump(mode="json") for name, f in findings.items()
        }
        user_prompt = (
            f"User query: {wrap_untrusted_content('user_query', user_query, 1500)}\n"
            f"Problem summary: {problem_summary}\n"
            f"Rubric confidence assessment: {rubric_breakdown}\n"
            f"Contradictions detected: {contradictions}\n"
            f"Agent findings:\n{wrap_untrusted_content('agent_findings', str(serialized_findings), 12000)}"
        )
        try:
            res = await self.llm_service.complete_json(
                system_prompt, user_prompt, reasoning_effort="medium", max_tokens=2400
            )
            data = res.parsed_json or {}
            status = data.get("status") or ("inconclusive" if is_inconclusive else "conclusive")
            if is_inconclusive and status != "inconclusive":
                status = "inconclusive"

            rc = data.get("root_cause") or {}
            report = RootCauseReport(
                status=status,
                problem_summary=str(data.get("problem_summary") or problem_summary),
                root_cause={
                    "title": str(rc.get("title") or "Root cause analysis"),
                    "description": str(rc.get("description") or ""),
                    "confidence": confidence,
                },
                failure_mechanism=[str(s) for s in (data.get("failure_mechanism") or [])],
                evidence=deduped_evidence[:25],
                contributing_factors=[str(c) for c in (data.get("contributing_factors") or [])],
                suggested_fix=data.get("suggested_fix") if isinstance(data.get("suggested_fix"), dict) else {},
                verification=[str(v) for v in (data.get("verification") or [])],
                confidence_assessment={
                    **rubric_breakdown,
                    "unverified_assumptions": data.get("unverified_assumptions") or [],
                    "alternative_explanations": data.get("alternative_explanations") or [],
                },
                limitations=[str(item) for item in (data.get("limitations") or [])] + contradictions,
                indexed_commit=indexed_commit,
                token_usage=TokenUsage(
                    prompt_tokens=total_usage.prompt_tokens + res.token_usage.prompt_tokens,
                    completion_tokens=total_usage.completion_tokens + res.token_usage.completion_tokens,
                    total_tokens=total_usage.total_tokens + res.token_usage.total_tokens,
                ).to_dict(),
            )
            return report, res.token_usage
        except Exception as exc:
            logger.exception("Report synthesis failed, using structured evidence fallback")
            report = RootCauseReport(
                status="inconclusive" if is_inconclusive else "conclusive",
                problem_summary=problem_summary,
                root_cause={
                    "title": "Synthesized from agent evidence (LLM synthesis fallback)",
                    "description": f"Synthesis encountered an error ({exc}); raw verified evidence is attached.",
                    "confidence": confidence,
                },
                failure_mechanism=observations[:6],
                evidence=deduped_evidence[:20],
                contributing_factors=hypotheses[:4],
                suggested_fix={"description": "Inspect the cited evidence locations manually."},
                verification=["Verify against failing test case or stack trace."],
                confidence_assessment=rubric_breakdown,
                limitations=contradictions + [f"Synthesis error: {exc}"],
                indexed_commit=indexed_commit,
                token_usage=total_usage.to_dict(),
            )
            return report, TokenUsage()
