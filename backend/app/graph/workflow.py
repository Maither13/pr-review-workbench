from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.graph.edges import route_after_hitl, route_after_sandbox
from app.graph.nodes import GraphNodeDeps, build_nodes
from app.graph.state import PRGraphState


def build_pr_workflow(deps: GraphNodeDeps, checkpointer: Any):
    """Compile the 5-node LangGraph workflow with persistent Checkpointer."""
    nodes = build_nodes(deps)
    builder = StateGraph(PRGraphState)

    builder.add_node("diff_planner", nodes["diff_planner"])
    builder.add_node("code_reviewer", nodes["code_reviewer"])
    builder.add_node("sandbox_runner", nodes["sandbox_runner"])
    builder.add_node("self_healing_fixer", nodes["self_healing_fixer"])
    builder.add_node("hitl_gate", nodes["hitl_gate"])

    builder.add_edge(START, "diff_planner")
    builder.add_edge("diff_planner", "code_reviewer")
    builder.add_edge("code_reviewer", "sandbox_runner")
    builder.add_conditional_edges(
        "sandbox_runner",
        route_after_sandbox,
        {
            "self_healing_fixer": "self_healing_fixer",
            "hitl_gate": "hitl_gate",
        },
    )
    builder.add_edge("self_healing_fixer", "sandbox_runner")
    builder.add_conditional_edges(
        "hitl_gate",
        route_after_hitl,
        {
            "self_healing_fixer": "self_healing_fixer",
            "__end__": END,
        },
    )

    return builder.compile(checkpointer=checkpointer)
