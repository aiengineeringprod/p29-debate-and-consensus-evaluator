"""Deterministic fixture debater. Offline, free and repeatable: it replays a scenario script and can inject faults.

Scripts answer by round number (the last entry repeats), so a scenario is a replayable record, not a live opinion.
The question text is displayed but does not change the script's answers.
"""

import asyncio
import copy
import json
from typing import Any

from ..budget import approximate_tokens
from ..errors import DependencyError
from .base import DebateRequest, DebateResult


class FixtureDebater:
    name = "fixture-scripted-debaters"

    def __init__(self, fault_injection: bool = True):
        self.fault_injection = fault_injection

    async def propose(self, scenario: dict[str, Any], request: DebateRequest) -> DebateResult:
        if self.fault_injection:
            for fault in scenario.get("faults", []):
                if fault["round"] == request.round and fault["debater"] == request.debater and request.attempt <= fault["attempts"]:
                    if fault["kind"] == "timeout":
                        # Never returns on its own; the runtime's attempt timeout cancels this await.
                        await asyncio.sleep(3600)
                    if fault["kind"] == "lost_reply":
                        raise DependencyError("UNKNOWN_REMOTE_OUTCOME", "The reply was lost after the request was sent")
        script = scenario["script"]
        entry = script[min(request.round - 1, len(script) - 1)]
        proposal = copy.deepcopy(entry.get(request.debater, {"option": None, "rationale": "No position scripted."}))
        return DebateResult(
            proposal=proposal,
            tokens_in=approximate_tokens(request.system_prompt + request.user_message),
            tokens_out=approximate_tokens(json.dumps(proposal)),
        )
