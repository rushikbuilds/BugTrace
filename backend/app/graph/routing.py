"""Conditional routing logic for the LangGraph debugging workflow."""

from __future__ import annotations

from app.graph.state import DebugState


def route_after_evaluation(state: DebugState) -> str:
    """Route back for targeted follow-up investigation or proceed to final synthesis."""
    if state.get("sufficient_evidence", False):
        return "synthesize_report"
    iteration = int(state.get("iteration_count", 0))
    max_iter = int(state.get("max_iterations", 3))
    if iteration + 1 >= max_iter:
        return "synthesize_report"
    return "identify_gaps"
