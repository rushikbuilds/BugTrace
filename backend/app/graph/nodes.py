"""LangGraph workflow nodes connecting the orchestrator and specialized agents."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from app.agents.code_search import CodeSearchAgent
from app.agents.commit_analyzer import CommitHistoryAgent
from app.agents.logs_analyzer import LogsAnalyzerAgent
from app.agents.orchestrator import OrchestratorAgent, aggregate_findings
from app.agents.pr_issues_analyzer import PRIssuesAnalyzerAgent
from app.graph.state import DebugState
from app.integrations.grok.client import GrokLLMService, TokenUsage
from app.models.domain import AgentFinding
from app.tools.base import ToolContext

SSECallback = Callable[[str, str, dict[str, Any]], Awaitable[None]]


@dataclass
class GraphRuntime:
    tool_ctx: ToolContext
    llm_service: GrokLLMService
    orchestrator: OrchestratorAgent
    agents: dict[str, Any]
    emit: Optional[SSECallback] = None

    @classmethod
    def build(
        cls,
        tool_ctx: ToolContext,
        llm_service: GrokLLMService,
        emit: Optional[SSECallback] = None,
    ) -> "GraphRuntime":
        return cls(
            tool_ctx=tool_ctx,
            llm_service=llm_service,
            orchestrator=OrchestratorAgent(llm_service),
            agents={
                "code_search": CodeSearchAgent(llm_service),
                "commit_history": CommitHistoryAgent(llm_service),
                "logs_analyzer": LogsAnalyzerAgent(llm_service),
                "pr_issues": PRIssuesAnalyzerAgent(llm_service),
            },
            emit=emit,
        )


def _merge_usage(existing: dict[str, int] | None, delta: TokenUsage) -> dict[str, int]:
    base = dict(existing or {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})
    base["prompt_tokens"] += delta.prompt_tokens
    base["completion_tokens"] += delta.completion_tokens
    base["total_tokens"] += delta.total_tokens
    return base


def build_nodes(rt: GraphRuntime) -> dict[str, Callable[[DebugState], Awaitable[dict[str, Any]]]]:
    async def _emit(event: str, message: str, payload: dict[str, Any] | None = None) -> None:
        if rt.emit:
            await rt.emit(event, message, payload or {})

    async def understand_query(state: DebugState) -> dict[str, Any]:
        has_logs = bool(state.get("log_inputs"))
        classification, usage = await rt.orchestrator.understand_query(
            user_query=state["user_query"],
            has_logs=has_logs,
            repo_overview=rt.tool_ctx.repository.structure.overview,
        )
        summary = classification.get("problem_summary", state["user_query"][:300])
        await _emit(
            "query_understood",
            f"Problem understood: {summary}",
            {"classification": classification},
        )
        return {
            "problem_summary": summary,
            "query_classification": classification,
            "token_usage": _merge_usage(state.get("token_usage"), usage),
        }

    async def plan_investigation(state: DebugState) -> dict[str, Any]:
        has_logs = bool(state.get("log_inputs")) or bool(
            (state.get("query_classification") or {}).get("has_stack_trace_or_logs")
        )
        tasks, usage = await rt.orchestrator.plan_investigation(
            user_query=state["user_query"],
            problem_summary=state.get("problem_summary", state["user_query"]),
            has_logs=has_logs,
            options=state.get("investigation_options") or {},
            evidence_gaps=state.get("evidence_gaps") or [],
            iteration_count=int(state.get("iteration_count", 0)),
        )
        active = [t["agent"] for t in tasks]
        await _emit(
            "investigation_planned",
            f"Planned round {int(state.get('iteration_count', 0)) + 1} with agents: {', '.join(active)}",
            {"tasks": tasks, "active_agents": active},
        )
        return {
            "investigation_plan": tasks,
            "active_agents": active,
            "token_usage": _merge_usage(state.get("token_usage"), usage),
        }

    async def execute_agents(state: DebugState) -> dict[str, Any]:
        plan = state.get("investigation_plan") or []
        options = state.get("investigation_options") or {}
        existing_findings = dict(state.get("agent_findings") or {})
        errors = list(state.get("errors") or [])

        async def _run_one(item: dict[str, str]) -> tuple[str, AgentFinding, TokenUsage]:
            agent_name = item["agent"]
            task = item["task"]
            agent = rt.agents.get(agent_name)
            if agent is None:
                return (
                    agent_name,
                    AgentFinding(
                        agent=agent_name,
                        finding="Unknown agent",
                        error=f"Agent '{agent_name}' not registered",
                        confidence=0.0,
                    ),
                    TokenUsage(),
                )
            await _emit("agent_started", f"Started {agent_name}", {"agent": agent_name, "task": task})
            finding, usage = await agent.investigate(
                ctx=rt.tool_ctx,
                task=task,
                user_query=state["user_query"],
                options=options,
                emit=rt.emit,
            )
            await _emit(
                "agent_completed",
                f"Completed {agent_name}",
                {
                    "agent": agent_name,
                    "confidence": finding.confidence,
                    "evidence_count": len(finding.evidence),
                    "error": finding.error,
                },
            )
            return agent_name, finding, usage

        results = await asyncio.gather(*[_run_one(item) for item in plan], return_exceptions=True)
        total_delta = TokenUsage()
        for res in results:
            if isinstance(res, Exception):
                errors.append(str(res))
                continue
            name, finding, usage = res
            total_delta.add(usage.prompt_tokens, usage.completion_tokens, usage.total_tokens)
            if finding.error:
                errors.append(f"{name}: {finding.error}")
            # Merge with prior round findings if agent runs again
            if name in existing_findings and not finding.error:
                prev = AgentFinding.model_validate(existing_findings[name])
                combined_ev = prev.evidence + finding.evidence
                combined_obs = list(dict.fromkeys(prev.observations + finding.observations))
                finding.evidence = combined_ev
                finding.observations = combined_obs
                finding.confidence = max(prev.confidence, finding.confidence)
            existing_findings[name] = finding.model_dump(mode="json")

        return {
            "agent_findings": existing_findings,
            "errors": errors,
            "token_usage": _merge_usage(state.get("token_usage"), total_delta),
        }

    async def aggregate_evidence(state: DebugState) -> dict[str, Any]:
        raw_findings = state.get("agent_findings") or {}
        parsed_findings = {
            name: AgentFinding.model_validate(val) for name, val in raw_findings.items()
        }
        deduped, _, _, contradictions = aggregate_findings(parsed_findings)

        code_ev = [e.model_dump(mode="json") for e in deduped if e.type == "source_code"]
        commit_ev = [e.model_dump(mode="json") for e in deduped if e.type == "commit"]
        log_ev = [e.model_dump(mode="json") for e in deduped if e.type == "log"]
        gh_ev = [e.model_dump(mode="json") for e in deduped if e.type in {"pull_request", "issue"}]

        await _emit(
            "evidence_aggregated",
            f"Aggregated {len(deduped)} unique evidence item(s)",
            {
                "total_evidence": len(deduped),
                "contradictions": contradictions,
            },
        )
        return {
            "retrieved_code": code_ev,
            "commit_evidence": commit_ev,
            "log_evidence": log_ev,
            "github_evidence": gh_ev,
        }

    async def evaluate_evidence(state: DebugState) -> dict[str, Any]:
        raw_findings = state.get("agent_findings") or {}
        parsed_findings = {
            name: AgentFinding.model_validate(val) for name, val in raw_findings.items()
        }
        sufficient, gaps, usage = await rt.orchestrator.evaluate_evidence(
            problem_summary=state.get("problem_summary", state["user_query"]),
            findings=parsed_findings,
            iteration_count=int(state.get("iteration_count", 0)),
            max_iterations=int(state.get("max_iterations", 3)),
        )
        return {
            "sufficient_evidence": sufficient,
            "evidence_gaps": gaps,
            "token_usage": _merge_usage(state.get("token_usage"), usage),
        }

    async def identify_gaps(state: DebugState) -> dict[str, Any]:
        iteration = int(state.get("iteration_count", 0)) + 1
        gaps = state.get("evidence_gaps") or ["Need deeper inspection of referenced symbols."]
        await _emit(
            "agent_progress",
            f"Continuing to investigation round {iteration + 1} to resolve gaps",
            {"gaps": gaps, "iteration": iteration},
        )
        return {
            "iteration_count": iteration,
            "follow_up_tasks": [{"agent": "code_search", "task": "; ".join(gaps)}],
        }

    async def synthesize_report(state: DebugState) -> dict[str, Any]:
        await _emit("synthesis_started", "Synthesizing root cause report", {})
        raw_findings = state.get("agent_findings") or {}
        parsed_findings = {
            name: AgentFinding.model_validate(val) for name, val in raw_findings.items()
        }
        u = state.get("token_usage") or {}
        total_usage = TokenUsage(
            prompt_tokens=int(u.get("prompt_tokens", 0)),
            completion_tokens=int(u.get("completion_tokens", 0)),
            total_tokens=int(u.get("total_tokens", 0)),
        )
        report, syn_usage = await rt.orchestrator.synthesize_report(
            user_query=state["user_query"],
            problem_summary=state.get("problem_summary", state["user_query"]),
            indexed_commit=rt.tool_ctx.repository.indexed_commit,
            findings=parsed_findings,
            total_usage=total_usage,
        )
        merged_usage = _merge_usage(u, syn_usage)
        report_dict = report.model_dump(mode="json")
        report_dict["token_usage"] = merged_usage
        await _emit(
            "report_completed",
            "Root cause report completed",
            {"status": report.status, "confidence": report.root_cause.get("confidence")},
        )
        return {
            "final_report": report_dict,
            "token_usage": merged_usage,
        }

    return {
        "understand_query": understand_query,
        "plan_investigation": plan_investigation,
        "execute_agents": execute_agents,
        "aggregate_evidence": aggregate_evidence,
        "evaluate_evidence": evaluate_evidence,
        "identify_gaps": identify_gaps,
        "synthesize_report": synthesize_report,
    }
