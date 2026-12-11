"""Commit History Analyzer Agent: investigates Git commits and recent regressions."""

from __future__ import annotations

from typing import Any

from app.agents.base import BaseInvestigationAgent
from app.models.domain import AgentFinding, EvidenceItem
from app.tools.base import RegisteredTool, ToolContext
from app.tools.git_tools import ListCommitsArgs, SearchCommitsArgs, get_git_tools


class CommitHistoryAgent(BaseInvestigationAgent):
    agent_name = "commit_history"
    reasoning_effort = "medium"
    system_instructions = (
        "You are the Commit History Analyzer Agent. Inspect Git commit history, diffs, "
        "file histories, and commit messages to detect potentially breaking changes or regressions. "
        "A recent commit is only evidence when correlated with the failure mechanism."
    )

    def get_tools(self, ctx: ToolContext, options: dict[str, Any]) -> list[RegisteredTool]:
        return get_git_tools()

    async def deterministic_fallback(
        self,
        ctx: ToolContext,
        task: str,
        user_query: str,
        options: dict[str, Any],
    ) -> AgentFinding:
        tools = {t.name: t for t in get_git_tools()}
        keywords = [w for w in user_query.split() if len(w) > 3][:4]
        matched_commits: list[dict[str, Any]] = []
        for kw in keywords:
            res = await tools["search_commits"].invoke(
                ctx, SearchCommitsArgs(query=kw, limit=3).model_dump()
            )
            for c in res.get("commits", []):
                if c.get("sha") not in {m.get("sha") for m in matched_commits}:
                    matched_commits.append(c)

        if not matched_commits:
            recent = await tools["list_recent_commits"].invoke(
                ctx, ListCommitsArgs(limit=5).model_dump()
            )
            matched_commits = recent.get("commits", [])

        if not matched_commits:
            return AgentFinding(
                agent=self.agent_name,
                finding="No Git commit history found for this repository.",
                confidence=0.1,
            )

        evidence = [
            EvidenceItem(
                type="commit",
                sha=c.get("sha"),
                description=f"Commit {c.get('short_sha')} changed {', '.join(c.get('changed_files', [])[:4])}",
                agent=self.agent_name,
                is_direct=True,
            )
            for c in matched_commits[:3]
        ]
        observations = [
            f"Commit {c.get('short_sha')} by {c.get('author_name')} modified {len(c.get('changed_files', []))} file(s)."
            for c in matched_commits[:3]
        ]
        return AgentFinding(
            agent=self.agent_name,
            finding=f"Identified {len(matched_commits)} relevant commit(s); most recent is {matched_commits[0].get('short_sha')}.",
            evidence=evidence,
            observations=observations,
            reasoning="Searched indexed Git commit history and changed file metadata.",
            confidence=0.55,
            tool_calls_used=max(1, len(keywords)),
        )
