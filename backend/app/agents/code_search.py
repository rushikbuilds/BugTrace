"""Code Search Agent: inspects repository structure, symbols, and execution paths."""

from __future__ import annotations

from typing import Any

from app.agents.base import BaseInvestigationAgent
from app.models.domain import AgentFinding, EvidenceItem
from app.tools.base import RegisteredTool, ToolContext
from app.tools.code_tools import CodeSearchArgs, get_code_tools
from app.tools.documentation_tools import get_documentation_tools


class CodeSearchAgent(BaseInvestigationAgent):
    agent_name = "code_search"
    reasoning_effort = "high"
    system_instructions = (
        "You are the Code Search Agent. Investigate the repository's source code using "
        "hybrid_code_search, semantic_code_search, keyword_code_search, get_symbol_definition, "
        "find_symbol_references, get_file_content, and get_repository_structure. "
        "Trace execution paths, conditional checks, null/undefined handling, and data flow. "
        "Always report exact file paths and line ranges."
    )

    def get_tools(self, ctx: ToolContext, options: dict[str, Any]) -> list[RegisteredTool]:
        tools = get_code_tools()
        if options.get("include_documentation", True):
            tools.extend(get_documentation_tools())
        return tools

    async def deterministic_fallback(
        self,
        ctx: ToolContext,
        task: str,
        user_query: str,
        options: dict[str, Any],
    ) -> AgentFinding:
        search_tool = next(t for t in get_code_tools() if t.name == "hybrid_code_search")
        query = f"{user_query} {task}".strip()
        res = await search_tool.invoke(ctx, CodeSearchArgs(query=query[:400], limit=5).model_dump())
        hits = res.get("results") or []
        evidence: list[EvidenceItem] = []
        observations: list[str] = []
        for h in hits[:4]:
            evidence.append(
                EvidenceItem(
                    type="source_code",
                    file=h.get("file_path"),
                    start_line=h.get("start_line"),
                    end_line=h.get("end_line"),
                    reference=h.get("chunk_id"),
                    description=f"Matched {h.get('symbol_type')} {h.get('symbol_name')} (score={h.get('score')})",
                    agent=self.agent_name,
                    is_direct=True,
                )
            )
            observations.append(
                f"Found `{h.get('symbol_name')}` in `{h.get('file_path')}` (lines {h.get('start_line')}-{h.get('end_line')})."
            )
        if not hits:
            return AgentFinding(
                agent=self.agent_name,
                finding="No matching code chunks were retrieved for the reported query.",
                confidence=0.15,
            )
        top = hits[0]
        return AgentFinding(
            agent=self.agent_name,
            finding=f"Relevant implementation located in `{top.get('file_path')}` ({top.get('symbol_name')}, lines {top.get('start_line')}-{top.get('end_line')}).",
            evidence=evidence,
            observations=observations,
            reasoning="Retrieved via AST-aware hybrid semantic and keyword code search.",
            confidence=0.65,
            tool_calls_used=1,
        )
