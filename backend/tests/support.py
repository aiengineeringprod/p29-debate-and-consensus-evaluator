"""In-memory sink and state builder for graph-level tests. No database is needed for these."""

import time
from collections import defaultdict
from typing import Any
from uuid import uuid4

from app.contracts import DebateLimits, DebateUsage
from app.debate.deps import DebateDeps
from app.debate.graph import RECURSION_LIMIT, build_graph
from app.debate.state import DebateState
from app.fixtures import load_json
from app.providers.fixture import FixtureDebater


class MemorySink:
    def __init__(self) -> None:
        self.events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.cancel = False

    async def add_event(self, debate_id: str, event: dict[str, Any]) -> None:
        self.events[debate_id].append(event)

    async def is_cancel_requested(self, debate_id: str) -> bool:
        return self.cancel

    def all_events(self) -> list[dict[str, Any]]:
        return [event for events in self.events.values() for event in events]


def make_deps(sink: MemorySink | None = None, model: Any = None, **overrides: Any) -> DebateDeps:
    settings = {"attempt_timeout_seconds": 0.05, "backoff_base_seconds": 0.001}
    settings.update(overrides)
    return DebateDeps(sink=sink or MemorySink(), model=model or FixtureDebater(), **settings)


def make_state(
    *,
    scenario: str = "persistent-split",
    question: str = "Should the outage flight be approved while the audit is open?",
    max_rounds: int = 3,
    threshold: float = 0.66,
    token_budget: int = 6000,
    max_retries: int = 2,
    deadline_seconds: float = 10.0,
) -> DebateState:
    limits = DebateLimits(
        max_rounds=max_rounds,
        consensus_threshold=threshold,
        token_budget=token_budget,
        deadline_seconds=deadline_seconds,
        max_retries=max_retries,
    )
    now = time.monotonic()
    return {
        "debate_id": str(uuid4()),
        "tenant_id": "unit-tenant",
        "caller_id": "unit-operator",
        "role": "operator",
        "purpose": "Decide a travel exception",
        "question": question,
        "scenario_name": scenario,
        "scenario": load_json("scenarios.json")["scenarios"][scenario],
        "limits": limits.model_dump(),
        "usage": DebateUsage().model_dump(),
        "started": now,
        "deadline": now + deadline_seconds,
        "seq": 0,
        "next": "debate_round",
        "round_index": 0,
        "rounds": [],
        "prior": {},
        "unresolved": [],
        "terminal": None,
    }


async def run_graph(state: DebateState, deps: DebateDeps) -> dict[str, Any]:
    graph = build_graph(deps)
    return await graph.ainvoke(state, {"recursion_limit": RECURSION_LIMIT})
