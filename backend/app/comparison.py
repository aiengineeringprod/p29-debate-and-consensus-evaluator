"""Matched-dataset evaluation using the existing validated debaters and LangGraph."""

import asyncio
import hashlib
import json
import logging
import random
import time
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from .budget import estimate_cost_usd
from .contracts import (
    COMPLETED_REASONS,
    STRATEGIES,
    ComparisonCase,
    ComparisonCreate,
    ComparisonDataset,
    ComparisonReport,
    DebateUsage,
    StrategyScorecard,
    TerminationReason,
)
from .debate.deps import DebateDeps
from .debate.graph import RECURSION_LIMIT, build_graph
from .debate.state import DebateState, terminal
from .fixtures import load_json
from .telemetry import tracer

logger = logging.getLogger("p29")


def dataset() -> ComparisonDataset:
    return ComparisonDataset.model_validate(load_json("comparison.json"))


class CaseEvents:
    def __init__(self):
        self.events: list[dict[str, Any]] = []

    async def add_event(self, debate_id: str, event: dict[str, Any]) -> None:
        self.events.append(event)

    async def is_cancel_requested(self, debate_id: str) -> bool:
        return False


async def evaluate(deps: DebateDeps, body: ComparisonCreate, cost_per_1k_usd: float) -> ComparisonReport:
    catalogue = dataset()
    scenarios = load_json("scenarios.json")
    corpus = load_json("corpus.json")
    manifest = {"dataset": catalogue.model_dump(), "scenarios": scenarios, "corpus": corpus}
    digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    questions = list(catalogue.questions)
    random.Random(body.seed).shuffle(questions)
    scorecards = []
    for strategy in STRATEGIES:
        deadline = time.monotonic() + body.deadline_seconds
        spent = 0
        cases = []
        for question in questions:
            events = CaseEvents()
            graph = build_graph(DebateDeps(events, deps.model, deps.attempt_timeout_seconds, deps.backoff_base_seconds))
            began = time.monotonic()
            state: DebateState = {
                "strategy": strategy,
                "debate_id": str(uuid4()),
                "tenant_id": body.tenant_id,
                "caller_id": body.caller_id,
                "role": "operator",
                "purpose": body.purpose,
                "question": question.question,
                "scenario_name": question.scenario,
                "scenario": scenarios["scenarios"][question.scenario],
                "limits": {
                    "max_rounds": body.max_rounds if strategy == "debate" else 1,
                    "consensus_threshold": 1 if strategy == "single_agent" else body.consensus_threshold,
                    "token_budget": max(0, body.token_budget - spent),
                    "deadline_seconds": body.deadline_seconds,
                    "max_retries": body.max_retries,
                },
                "usage": DebateUsage().model_dump(),
                "started": began,
                "deadline": deadline,
                "seq": 0,
                "next": "debate_round",
                "round_index": 0,
                "rounds": [],
                "prior": {},
                "unresolved": [],
                "terminal": None,
            }
            try:
                async with asyncio.timeout(max(0, deadline - began) + 0.1):
                    state = await graph.ainvoke(state, {"recursion_limit": RECURSION_LIMIT})
            except TimeoutError:
                state["terminal"] = terminal("timed_out", "DEADLINE_EXCEEDED", "Strategy deadline exceeded")
            final = state["terminal"]
            if final is None:
                raise RuntimeError("Comparison graph ended without a terminal result")
            reason = TerminationReason(final["reason"])
            usage = DebateUsage(**state["usage"])
            spent += usage.tokens_in + usage.tokens_out
            rounds = state["rounds"]
            choices = {p["option"] for p in rounds[-1]["positions"] if p["status"] == "valid"} if rounds else set()
            option = final.get("verdict_option")
            cases.append(
                ComparisonCase(
                    question_id=question.id,
                    reference_option=question.reference_option,
                    option=option,
                    correct=option == question.reference_option,
                    status="completed" if reason in COMPLETED_REASONS else "failed",
                    termination_reason=reason,
                    disagreement=len(choices) > 1 if choices else None,
                    usage=usage,
                    usage_complete=reason
                    not in {
                        TerminationReason.TIMED_OUT,
                        TerminationReason.DEPENDENCY_FAILED,
                        TerminationReason.UNKNOWN_OUTCOME,
                    },
                    latency_ms=(time.monotonic() - began) * 1000,
                    rounds=rounds,
                    events=events.events,
                )
            )
        observed = [case for case in cases if case.disagreement is not None]
        disagreements = sum(case.disagreement is True for case in observed)
        correct = sum(case.correct for case in cases)
        scorecards.append(
            StrategyScorecard(
                strategy=strategy,
                questions=len(cases),
                correct=correct,
                correctness=correct / len(cases),
                disagreement_questions=disagreements,
                observed_questions=len(observed),
                disagreement_rate=disagreements / len(observed) if observed else None,
                failed_questions=sum(case.status == "failed" for case in cases),
                reported_tokens=spent,
                usage_complete=all(case.usage_complete for case in cases),
                estimated_cost_usd=estimate_cost_usd(spent, 0, cost_per_1k_usd),
                cases=cases,
            )
        )
    return ComparisonReport(
        dataset_version=catalogue.version,
        dataset_sha256=digest,
        provider=deps.model.name,
        seed=body.seed,
        question_order=[q.id for q in questions],
        settings=body,
        scorecards=scorecards,
    )


async def execute_comparison(
    store: Any, deps: DebateDeps, comparison_id: str, body: ComparisonCreate, cost: float
) -> None:
    try:
        await store.update_comparison(comparison_id, status="running")
        with tracer.start_as_current_span("comparison.evaluate"):
            report = await evaluate(deps, body, cost)
        await store.update_comparison(
            comparison_id,
            status="completed",
            report=report.model_dump(mode="json"),
            finished_at=datetime.now(UTC),
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("comparison_failed id_hash=%s", hashlib.sha256(comparison_id.encode()).hexdigest()[:10])
        await store.update_comparison(
            comparison_id,
            status="failed",
            error_code="COMPARISON_FAILED",
            finished_at=datetime.now(UTC),
        )
