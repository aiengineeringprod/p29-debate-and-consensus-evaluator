"""Provider-neutral debater interface. A debater only proposes; validation and the scorer decide what counts."""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class DebateRequest:
    debater: str
    round: int
    attempt: int
    system_prompt: str
    user_message: str
    options: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class DebateResult:
    proposal: Any
    tokens_in: int
    tokens_out: int


class Debater(Protocol):
    name: str

    async def propose(self, scenario: dict[str, Any], request: DebateRequest) -> DebateResult: ...
