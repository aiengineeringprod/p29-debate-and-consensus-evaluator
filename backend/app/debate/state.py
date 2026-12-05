"""Shared graph state. Nodes return partial updates; the terminal record is set once and then only read."""

from typing import Any, TypedDict

from ..contracts import Strategy


class DebateState(TypedDict, total=False):
    strategy: Strategy
    debate_id: str
    tenant_id: str
    caller_id: str
    role: str
    purpose: str
    question: str
    scenario_name: str
    scenario: dict[str, Any]
    limits: dict[str, Any]
    usage: dict[str, Any]
    started: float
    deadline: float
    seq: int
    next: str
    round_index: int
    rounds: list[dict[str, Any]]
    prior: dict[str, str | None]
    unresolved: list[dict[str, Any]]
    terminal: dict[str, Any] | None


def terminal(reason: str, error_code: str | None, message: str, **extra: Any) -> dict[str, Any]:
    return {"reason": str(reason), "error_code": error_code, "message": message, **extra}
