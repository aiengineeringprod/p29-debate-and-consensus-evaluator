"""Debate execution: background tasks, capacity limits, the hard deadline guard and final persistence."""

import asyncio
import hashlib
import logging
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from ..budget import estimate_cost_usd
from ..contracts import COMPLETED_REASONS, DebateLimits, DebateUsage, TerminationReason
from ..errors import DomainError
from ..telemetry import debate_seconds, debates_finished, rounds_histogram, verdicts_total
from .deps import DebateDeps
from .graph import RECURSION_LIMIT, build_graph
from .state import DebateState, terminal

logger = logging.getLogger("p29")
HARD_GUARD_GRACE_SECONDS = 1.0
REASON_ERROR_CODE = {
    TerminationReason.BUDGET_EXHAUSTED: "BUDGET_EXHAUSTED",
    TerminationReason.TIMED_OUT: "DEADLINE_EXCEEDED",
    TerminationReason.CANCELLED: "RUN_CANCELLED",
    TerminationReason.DEPENDENCY_FAILED: "DEPENDENCY_UNAVAILABLE",
    TerminationReason.UNKNOWN_OUTCOME: "UNKNOWN_REMOTE_OUTCOME",
    TerminationReason.INTERNAL_FAILURE: "INTERNAL_FAILURE",
}


class DebateRunner:
    def __init__(self, deps: DebateDeps, store: Any, max_concurrent: int, cost_per_1k_usd: float):
        self.deps = deps
        self.store = store
        self.max_concurrent = max_concurrent
        self.cost_per_1k_usd = cost_per_1k_usd
        self.graph = build_graph(deps)
        self._tasks: set[asyncio.Task] = set()

    @property
    def active(self) -> int:
        return len(self._tasks)

    def submit(self, row: dict[str, Any], question: str, scenario: dict[str, Any]) -> None:
        self.submit_work(lambda: self._execute(row, question, scenario))

    def submit_work(self, factory: Callable[[], Coroutine[Any, Any, None]]) -> None:
        if self.active >= self.max_concurrent:
            raise DomainError(429, "CAPACITY_EXHAUSTED", "Too many debates are active. Retry after one finishes.")
        task = asyncio.create_task(factory())
        self._tasks.add(task)
        task.add_done_callback(self._finished)

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error("background_execution_failed", exc_info=task.exception())

    async def cancel_all(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _execute(self, row: dict[str, Any], question: str, scenario: dict[str, Any]) -> None:
        debate_id = row["id"]
        started = time.monotonic()
        limits = DebateLimits(**row["limits"])
        await self.store.update_debate(debate_id, status="running", started_at=datetime.now(UTC))
        state: DebateState = {
            "debate_id": debate_id,
            "tenant_id": row["tenant_id"],
            "caller_id": row["caller_id"],
            "role": row["role"],
            "purpose": row["purpose"],
            "question": question,
            "scenario_name": row["scenario"],
            "scenario": scenario,
            "limits": limits.model_dump(),
            "usage": DebateUsage().model_dump(),
            "started": started,
            "deadline": started + limits.deadline_seconds,
            "seq": 0,
            "next": "debate_round",
            "round_index": 0,
            "rounds": [],
            "prior": {},
            "unresolved": [],
            "terminal": None,
        }
        try:
            async with asyncio.timeout(limits.deadline_seconds + HARD_GUARD_GRACE_SECONDS):
                async for chunk in self.graph.astream(state, {"recursion_limit": RECURSION_LIMIT}, stream_mode="updates"):
                    for update in chunk.values():
                        if update:
                            state.update(update)
                        await self._persist_progress(debate_id, state)
            final = state.get("terminal") or terminal(str(TerminationReason.INTERNAL_FAILURE), "INTERNAL_FAILURE",
                                                      "The graph ended early")
        except TimeoutError:
            final = terminal(str(TerminationReason.TIMED_OUT), "DEADLINE_EXCEEDED",
                             "The debate exceeded its hard deadline guard")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a debate must end in a recorded state, never hang
            logger.exception("debate_failed debate_hash=%s", hashlib.sha256(debate_id.encode()).hexdigest()[:10])
            final = terminal(str(TerminationReason.INTERNAL_FAILURE), "INTERNAL_FAILURE",
                             "The runtime failed unexpectedly")

        reason = TerminationReason(final["reason"])
        completed = reason in COMPLETED_REASONS
        usage = DebateUsage(**state["usage"]).model_copy(
            update={"elapsed_ms": int((time.monotonic() - started) * 1000)}
        )
        error_code = None if completed else (final.get("error_code") or REASON_ERROR_CODE[reason])
        last_valid = state.get("rounds", [])[-1]["positions"] if state.get("rounds") else []
        citations = sorted({c for p in last_valid if p["status"] == "valid" for c in p["citations"]})
        await self.store.update_debate(
            debate_id,
            status="completed" if completed else "failed",
            termination_reason=reason.value,
            error_code=error_code,
            error_message=None if completed else final["message"][:300],
            verdict=final.get("verdict"),
            verdict_option=final.get("verdict_option"),
            final_score=final.get("final_score"),
            rounds=state.get("rounds", []),
            unresolved=state.get("unresolved", []),
            citations=citations,
            usage=usage.model_dump(),
            estimated_cost_usd=estimate_cost_usd(usage.tokens_in, usage.tokens_out, self.cost_per_1k_usd),
            finished_at=datetime.now(UTC),
        )
        debates_finished.labels(reason.value).inc()
        if final.get("verdict"):
            verdicts_total.labels(final["verdict"]).inc()
        rounds_histogram.observe(usage.rounds)
        debate_seconds.observe(time.monotonic() - started)
        logger.info("debate_finished reason=%s rounds=%s", reason.value, usage.rounds)

    async def _persist_progress(self, debate_id: str, state: DebateState) -> None:
        usage = DebateUsage(**state["usage"]).model_copy(
            update={"elapsed_ms": int((time.monotonic() - state["started"]) * 1000)}
        )
        await self.store.update_debate(
            debate_id, usage=usage.model_dump(), rounds=state.get("rounds", []),
        )
