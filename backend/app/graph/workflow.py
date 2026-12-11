"""Compiled LangGraph multi-agent debugging StateGraph."""

from __future__ import annotations

from typing import Any, Optional

from langgraph.graph import END, START, StateGraph

from app.graph.nodes import GraphRuntime, SSECallback, build_nodes
from app.graph.routing import route_after_evaluation
from app.graph.state import DebugState
from app.integrations.grok.client import GrokLLMService
from app.tools.base import ToolContext


def build_debug_workflow(
    tool_ctx: ToolContext,
    llm_service: GrokLLMService,
    emit: Optional[SSECallback] = None,
) -> Any:
    """Compile and return the LangGraph debugging workflow."""
    runtime = GraphRuntime.build(tool_ctx=tool_ctx, llm_service=llm_service, emit=emit)
    nodes = build_nodes(runtime)

    graph = StateGraph(DebugState)
    graph.add_node("understand_query", nodes["understand_query"])
    graph.add_node("plan_investigation", nodes["plan_investigation"])
    graph.add_node("execute_agents", nodes["execute_agents"])
    graph.add_node("aggregate_evidence", nodes["aggregate_evidence"])
    graph.add_node("evaluate_evidence", nodes["evaluate_evidence"])
    graph.add_node("identify_gaps", nodes["identify_gaps"])
    graph.add_node("synthesize_report", nodes["synthesize_report"])

    graph.add_edge(START, "understand_query")
    graph.add_edge("understand_query", "plan_investigation")
    graph.add_edge("plan_investigation", "execute_agents")
    graph.add_edge("execute_agents", "aggregate_evidence")
    graph.add_edge("aggregate_evidence", "evaluate_evidence")
    graph.add_conditional_edges(
        "evaluate_evidence",
        route_after_evaluation,
        {
            "identify_gaps": "identify_gaps",
            "synthesize_report": "synthesize_report",
        },
    )
    graph.add_edge("identify_gaps", "plan_investigation")
    graph.add_edge("synthesize_report", END)

    return graph.compile()
