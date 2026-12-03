"""Dependencies shared by every node of one graph. Built once per application and reused."""

from dataclasses import dataclass
from typing import Any, Protocol

from ..providers.base import Debater


class EventSink(Protocol):
    """Where events and cancellation live. The database store and the test memory sink both fit."""

    async def add_event(self, debate_id: str, event: dict[str, Any]) -> None: ...
    async def is_cancel_requested(self, debate_id: str) -> bool: ...


@dataclass(frozen=True)
class DebateDeps:
    sink: EventSink
    model: Debater
    attempt_timeout_seconds: float = 2.0
    backoff_base_seconds: float = 0.05
