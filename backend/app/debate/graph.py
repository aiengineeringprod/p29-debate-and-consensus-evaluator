"""LangGraph wiring for one bounded debate. Every edge is explicit.

debate_round -> score_round -> (debate_round | finish) ; any terminal decision routes to finish, then END.
The round bound is enforced in score_round: when max_rounds is reached without consensus the verdict is no_consensus.
"""

from collections.abc import Callable
from typing import Any

from langgraph.graph import END, START, StateGraph

from ..telemetry import tracer
from .deps import DebateDeps
from .nodes import make_finish_node, make_round_node, make_score_node
from .state import DebateState

NODES = ("debate_round", "score_round", "finish")
# Each round costs two supersteps (debate_round, score_round). Budgets and the MAX_ROUNDS cap bound the run far below.
RECURSION_LIMIT = 100


def traced(name: str, node: Callable[[DebateState], Any]) -> Callable[[DebateState], Any]:
    async def wrapper(state: DebateState) -> dict[str, Any]:
        with tracer.start_as_current_span(f"debate.node.{name}") as span:
            span.set_attribute("debate.round", state.get("round_index", 0))
            return await node(state)

    return wrapper


def _route(state: DebateState) -> str:
    if state.get("terminal"):
        return "finish"
    return state.get("next") or "finish"


def build_graph(deps: DebateDeps):
    graph = StateGraph(DebateState)
    graph.add_node("debate_round", traced("debate_round", make_round_node(deps)))
    graph.add_node("score_round", traced("score_round", make_score_node(deps)))
    graph.add_node("finish", traced("finish", make_finish_node(deps)))
    graph.add_edge(START, "debate_round")
    for source in ("debate_round", "score_round"):
        graph.add_conditional_edges(source, _route, {name: name for name in NODES})
    graph.add_edge("finish", END)
    return graph.compile()
