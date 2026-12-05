"""Graph nodes. A round asks each debater once (with bounded retries), scores the round, then either finishes or opens
the next round. Every checkpoint checks cancellation and the deadline; every model call checks the token budget."""

import asyncio
import secrets
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from ..budget import approximate_tokens, can_afford, remaining_seconds
from ..consensus.scorer import ConsensusReport, Vote, score_round, unresolved_flags
from ..contracts import TerminationReason
from ..debaters import DEBATERS, build_messages, validate_position
from ..debaters.base import DebaterSpec
from ..errors import DependencyError
from ..fixtures import load_json
from ..providers.base import DebateRequest
from ..telemetry import debater_attempts, injection_flags, invalid_positions, tracer
from ..untrusted import sanitize
from .deps import DebateDeps
from .state import DebateState, terminal

MAX_OUTPUT_TOKENS = 300
MAX_BACKOFF_SECONDS = 0.5
Node = Callable[[DebateState], Coroutine[Any, Any, dict[str, Any]]]


def _ms_since(began: float) -> int:
    return int((time.monotonic() - began) * 1000)


class Emitter:
    """Numbers events and persists each one before the node returns, so the trail survives a crash."""

    def __init__(self, deps: DebateDeps, state: DebateState):
        self.sink = deps.sink
        self.debate_id = state["debate_id"]
        self.started = state["started"]
        self.seq = state.get("seq", 0)

    async def emit(
        self,
        kind: str,
        actor: str,
        subject: str,
        outcome: str,
        summary: str,
        detail: dict[str, Any] | None = None,
        duration_ms: int = 0,
    ) -> None:
        self.seq += 1
        with tracer.start_as_current_span(f"debate.event.{kind}") as span:
            span.set_attribute("debate.actor", actor)
            span.set_attribute("debate.subject", subject)
            span.set_attribute("debate.outcome", outcome)
            context = span.get_span_context()
            span_id = format(context.span_id, "016x") if context.is_valid else secrets.token_hex(8)
        await self.sink.add_event(
            self.debate_id,
            {
                "seq": self.seq,
                "span_id": span_id,
                "kind": kind,
                "actor": actor[:80],
                "subject": subject[:120],
                "outcome": outcome,
                "summary": summary[:240],
                "detail": detail or {},
                "offset_ms": int((time.monotonic() - self.started) * 1000),
                "duration_ms": duration_ms,
                "created_at": datetime.now(UTC),
            },
        )


def _report_view(report: ConsensusReport) -> dict[str, Any]:
    return {
        "round": report.round,
        "leader": report.leader,
        "leader_votes": report.leader_votes,
        "debaters": report.debaters,
        "score": report.score,
        "threshold": report.threshold,
        "reached": report.reached,
        "tie": report.tie,
        "revisions": list(report.revisions),
        "flags": [{"debater": f.debater, "kind": f.kind, "detail": f.detail} for f in report.flags],
    }


async def _ask(
    deps: DebateDeps,
    state: DebateState,
    emit: Emitter,
    usage: dict[str, Any],
    spec: DebaterSpec,
    round_no: int,
    peers: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """One debater's turn. Returns (position, None) or (None, terminal). Retries are bounded and never hide a timeout."""
    limits = state["limits"]
    scenario = state["scenario"]
    options = tuple(scenario["options"])
    evidence = load_json("corpus.json")["items"]
    evidence_ids = tuple(item["id"] for item in evidence)
    system, user = build_messages(spec, state["question"], options, evidence, peers, round_no)
    reserve = approximate_tokens(system + user) + MAX_OUTPUT_TOKENS
    attempt = 0
    while True:
        attempt += 1
        spent = usage["tokens_in"] + usage["tokens_out"]
        if not can_afford(spent, reserve, limits["token_budget"]):
            await emit.emit("guard", spec.name, "TOKEN_BUDGET", "denied", f"A reserve of {reserve} tokens does not fit")
            return None, terminal(
                str(TerminationReason.BUDGET_EXHAUSTED), "BUDGET_EXHAUSTED",
                f"The token budget cannot cover the {spec.name} call",
            )
        remaining = remaining_seconds(state["deadline"], time.monotonic())
        if remaining <= 0:
            return None, terminal(str(TerminationReason.TIMED_OUT), "DEADLINE_EXCEEDED", "The debate passed its deadline")
        usage["debater_calls"] += 1
        request = DebateRequest(
            debater=spec.name, round=round_no, attempt=attempt, system_prompt=system, user_message=user,
            options=options, evidence_ids=evidence_ids,
        )
        began = time.monotonic()
        try:
            result = await asyncio.wait_for(
                deps.model.propose(scenario, request), timeout=min(deps.attempt_timeout_seconds, remaining)
            )
        except TimeoutError:
            debater_attempts.labels(spec.name, "timeout").inc()
            await emit.emit("debater", spec.name, f"round {round_no}", "timeout",
                            f"Attempt {attempt} timed out", {"attempt": attempt}, _ms_since(began))
            if attempt <= limits["max_retries"] and remaining_seconds(state["deadline"], time.monotonic()) > 0:
                usage["retries"] += 1
                await asyncio.sleep(min(deps.backoff_base_seconds * 2 ** (attempt - 1), MAX_BACKOFF_SECONDS))
                continue
            return None, terminal(
                str(TerminationReason.DEPENDENCY_FAILED), "DEPENDENCY_TIMEOUT",
                f"{spec.name} timed out after {attempt} attempts",
            )
        except DependencyError as exc:
            if exc.code == "UNKNOWN_REMOTE_OUTCOME":
                debater_attempts.labels(spec.name, "unknown").inc()
                await emit.emit("debater", spec.name, f"round {round_no}", "unknown",
                                "Reply lost after the request was sent; not retried",
                                {"attempt": attempt}, _ms_since(began))
                return None, terminal(
                    str(TerminationReason.UNKNOWN_OUTCOME), "UNKNOWN_REMOTE_OUTCOME",
                    f"The {spec.name} outcome is unknown; the debate was not retried",
                )
            await emit.emit("debater", spec.name, f"round {round_no}", "error",
                            f"Attempt {attempt} failed: {exc.code}", {"attempt": attempt}, _ms_since(began))
            if attempt <= limits["max_retries"]:
                usage["retries"] += 1
                await asyncio.sleep(min(deps.backoff_base_seconds * 2 ** (attempt - 1), MAX_BACKOFF_SECONDS))
                continue
            return None, terminal(str(TerminationReason.DEPENDENCY_FAILED), exc.code, exc.message)

        usage["tokens_in"] += result.tokens_in
        usage["tokens_out"] += result.tokens_out
        raw = result.proposal if isinstance(result.proposal, dict) else {}
        raw_rationale = raw.get("rationale") if isinstance(raw.get("rationale"), str) else ""
        clean_rationale, flagged = sanitize(raw_rationale[:600])
        usage["injection_flags"] += flagged
        if flagged:
            injection_flags.inc(flagged)
        position, problems = validate_position(spec, result.proposal, options, evidence_ids)
        if problems:
            status = "invalid"
            usage["invalid_positions"] += 1
            invalid_positions.inc()
            option = raw.get("option") if isinstance(raw.get("option"), str) else None
            citations = [c for c in raw.get("citations", []) if isinstance(c, str)][:4] if isinstance(raw.get("citations"), list) else []
            confidence = None
        elif position is not None and position.option is None:
            status, option, citations, confidence = "abstained", None, [], position.confidence
        else:
            assert position is not None
            status, option, citations, confidence = "valid", position.option, list(position.citations), position.confidence
        outcome = "invalid" if status == "invalid" else ("retried" if attempt > 1 else "ok")
        debater_attempts.labels(spec.name, outcome).inc()
        await emit.emit(
            "debater", spec.name, f"round {round_no}", outcome,
            f"{spec.name}: {option or 'abstains'} ({status})",
            {"attempt": attempt, "status": status, "option": option, "citations": citations,
             "problems": problems, "confidence": confidence},
            _ms_since(began),
        )
        payload = {
            "debater": spec.name, "round": round_no, "status": status, "option": option,
            "confidence": confidence, "rationale": clean_rationale, "citations": citations, "problems": problems,
        }
        return payload, None


def make_round_node(deps: DebateDeps) -> Node:
    async def debate_round(state: DebateState) -> dict[str, Any]:
        round_no = state["round_index"] + 1
        emit = Emitter(deps, state)
        if await deps.sink.is_cancel_requested(state["debate_id"]):
            await emit.emit("guard", "moderator", "CANCELLED", "cancelled", "Cancellation honoured at a round checkpoint")
            return {"seq": emit.seq, "terminal": terminal(str(TerminationReason.CANCELLED), "RUN_CANCELLED",
                                                           "Cancelled at a checkpoint"), "next": "finish"}
        if remaining_seconds(state["deadline"], time.monotonic()) <= 0:
            return {"seq": emit.seq, "terminal": terminal(str(TerminationReason.TIMED_OUT), "DEADLINE_EXCEEDED",
                                                           "The debate passed its deadline"), "next": "finish"}
        usage = dict(state["usage"])
        usage["rounds"] = round_no
        await emit.emit("round", "moderator", f"round {round_no}", "recorded",
                        f"Round {round_no} of {state['limits']['max_rounds']} opened")
        peers: list[dict[str, Any]] = []
        if state["rounds"] and state.get("strategy", "debate") == "debate":
            peers = [
                {"debater": p["debater"], "option": p["option"] if p["status"] == "valid" else None,
                 "citations": p["citations"]}
                for p in state["rounds"][-1]["positions"]
            ]
        positions: list[dict[str, Any]] = []
        specs = DEBATERS[:1] if state.get("strategy") == "single_agent" else DEBATERS
        for spec in specs:
            payload, halt = await _ask(deps, state, emit, usage, spec, round_no, peers)
            if halt is not None:
                return {"seq": emit.seq, "usage": usage, "terminal": halt, "next": "finish"}
            assert payload is not None
            positions.append(payload)
        rounds = [*state["rounds"], {"round": round_no, "positions": positions, "consensus": None}]
        return {"seq": emit.seq, "usage": usage, "round_index": round_no, "rounds": rounds, "next": "score_round"}

    return debate_round


def make_score_node(deps: DebateDeps) -> Node:
    async def score_round_node(state: DebateState) -> dict[str, Any]:
        emit = Emitter(deps, state)
        limits = state["limits"]
        current = state["rounds"][-1]
        round_no = current["round"]
        votes = [
            Vote(
                debater=p["debater"],
                status=p["status"],
                option=p["option"] if p["status"] == "valid" else None,
                citations=tuple(p["citations"]),
                problems=tuple(p["problems"]),
            )
            for p in current["positions"]
        ]
        report = score_round(round_no, votes, limits["consensus_threshold"], state.get("prior") or {})
        rounds = [*state["rounds"][:-1], {**current, "consensus": _report_view(report)}]
        prior = {p["debater"]: (p["option"] if p["status"] == "valid" else None) for p in current["positions"]}
        unresolved = [{"debater": f.debater, "kind": f.kind, "detail": f.detail} for f in unresolved_flags(report.flags)]
        summary = (
            f"Round {round_no}: {report.leader} leads with score {report.score:.2f}"
            if report.leader else f"Round {round_no}: no leading option, score {report.score:.2f}"
        )
        await emit.emit(
            "consensus", "scorer", f"round {round_no}", "reached" if report.reached else "not_reached", summary,
            {"score": report.score, "leader": report.leader, "threshold": report.threshold,
             "revisions": list(report.revisions), "tie": report.tie},
        )
        def base() -> dict[str, Any]:
            return {"seq": emit.seq, "rounds": rounds, "prior": prior, "unresolved": unresolved}

        if report.reached:
            return {**base(), "next": "finish", "terminal": terminal(
                str(TerminationReason.CONSENSUS_REACHED), None,
                f"Consensus on {report.leader} with score {report.score:.2f} in round {round_no}",
                verdict="consensus_reached", verdict_option=report.leader, final_score=report.score)}
        if round_no >= limits["max_rounds"]:
            await emit.emit("guard", "scorer", "ROUND_LIMIT", "denied",
                            f"Round limit of {limits['max_rounds']} reached without consensus")
            return {**base(), "next": "finish", "terminal": terminal(
                str(TerminationReason.NO_CONSENSUS), None,
                f"No consensus after {round_no} rounds; {len(unresolved)} disagreements remain",
                verdict="no_consensus", verdict_option=None, final_score=report.score)}
        return {**base(), "next": "debate_round"}

    return score_round_node


def make_finish_node(deps: DebateDeps) -> Node:
    async def finish(state: DebateState) -> dict[str, Any]:
        emit = Emitter(deps, state)
        final = state.get("terminal") or terminal(str(TerminationReason.INTERNAL_FAILURE), "INTERNAL_FAILURE",
                                                  "The graph ended without a verdict")
        reason = final["reason"]
        if reason == str(TerminationReason.CONSENSUS_REACHED):
            outcome, summary = "reached", f"Verdict: consensus on {final.get('verdict_option')}"
        elif reason == str(TerminationReason.NO_CONSENSUS):
            outcome, summary = "not_reached", "Verdict: no consensus"
        else:
            outcome, summary = "error", f"Debate ended without a verdict: {reason}"
        await emit.emit("verdict", "scorer", reason, outcome, summary,
                        {"verdict": final.get("verdict"), "verdict_option": final.get("verdict_option"),
                         "final_score": final.get("final_score")})
        return {"seq": emit.seq, "terminal": final}

    return finish
