"""PR and Issues Analyzer Agent: investigates historical bugs, PR diffs, and review comments."""

from __future__ import annotations

from typing import Any

from app.agents.base import BaseInvestigationAgent
from app.models.domain import AgentFinding, EvidenceItem
from app.tools.base import RegisteredTool, ToolContext
from app.tools.github_tools import SearchGitHubArgs, get_github_tools


class PRIssuesAnalyzerAgent(BaseInvestigationAgent):
    agent_name = "pr_issues"
    reasoning_effort = "medium"
    system_instructions = (
        "You are the PR and Issues Analyzer Agent. Search GitHub issues, pull requests, "
        "diffs, and code review comments to determine if this problem occurred before, "
        "whether a workaround exists, or if a past PR touched the failing subsystem."
    )

    def get_tools(self, ctx: ToolContext, options: dict[str, Any]) -> list[RegisteredTool]:
        return get_github_tools()

    async def deterministic_fallback(
        self,
        ctx: ToolContext,
        task: str,
        user_query: str,
        options: dict[str, Any],
    ) -> AgentFinding:
        tools = {t.name: t for t in get_github_tools()}
        res = await tools["find_related_discussions"].invoke(
            ctx, SearchGitHubArgs(query=user_query[:250], limit=5).model_dump()
        )
        issues = res.get("issues") or []
        prs = res.get("pull_requests") or []
        evidence: list[EvidenceItem] = []
        observations: list[str] = []

        for issue in issues[:3]:
            evidence.append(
                EvidenceItem(
                    type="issue",
                    number=issue.get("number"),
                    description=f"Issue #{issue.get('number')} ({issue.get('state')})",
                    agent=self.agent_name,
                    is_direct=True,
                )
            )
            observations.append(f"Found related GitHub issue #{issue.get('number')} ({issue.get('state')}).")

        for pr in prs[:3]:
            evidence.append(
                EvidenceItem(
                    type="pull_request",
                    number=pr.get("number"),
                    sha=pr.get("merged_commit_sha"),
                    description=f"PR #{pr.get('number')} ({pr.get('state')})",
                    agent=self.agent_name,
                    is_direct=True,
                )
            )
            observations.append(f"Found related pull request #{pr.get('number')} ({pr.get('state')}).")

        if not evidence:
            return AgentFinding(
                agent=self.agent_name,
                finding="No matching GitHub issues or pull requests found in synchronized metadata.",
                confidence=0.15,
                tool_calls_used=1,
            )

        return AgentFinding(
            agent=self.agent_name,
            finding=f"Found {len(issues)} related issue(s) and {len(prs)} pull request(s).",
            evidence=evidence,
            observations=observations,
            reasoning="Searched synchronized GitHub issues and pull requests.",
            confidence=0.6,
            tool_calls_used=1,
        )
