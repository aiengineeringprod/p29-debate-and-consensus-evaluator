"""Versioned API and domain contracts. Extra fields are rejected everywhere.

A debater's position uses `Position`, which forbids identity fields: tenant, caller and role come only from the
authenticated credential, never from model output.
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

API_VERSION = "v1"
POLICY_VERSION = "consensus-policy-2026.12-v1"
TENANT_PATTERN = r"^[A-Za-z0-9._-]{1,80}$"
CALLER_PATTERN = r"^[A-Za-z0-9._@-]{1,80}$"
MAX_ROUNDS_CAP = 5
COMPARISON_VERSION = "p29-comparison-v1"
Strategy = Literal["single_agent", "debate", "independent_vote"]
STRATEGIES: tuple[Strategy, ...] = ("single_agent", "debate", "independent_vote")


class Role(StrEnum):
    READER = "reader"
    OPERATOR = "operator"
    STEWARD = "steward"


ROLE_ORDER: tuple[Role, ...] = (Role.READER, Role.OPERATOR, Role.STEWARD)


def role_at_least(role: str, required: str) -> bool:
    return ROLE_ORDER.index(Role(role)) >= ROLE_ORDER.index(Role(required))


class Principal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    tenant_id: str = Field(pattern=TENANT_PATTERN)
    caller_id: str = Field(pattern=CALLER_PATTERN)
    role: Role


class Verdict(StrEnum):
    CONSENSUS_REACHED = "consensus_reached"
    NO_CONSENSUS = "no_consensus"


class TerminationReason(StrEnum):
    CONSENSUS_REACHED = "consensus_reached"
    NO_CONSENSUS = "no_consensus"
    BUDGET_EXHAUSTED = "budget_exhausted"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    DEPENDENCY_FAILED = "dependency_failed"
    UNKNOWN_OUTCOME = "unknown_outcome"
    INTERNAL_FAILURE = "internal_failure"


# Both verdicts are valid completions. Every other reason is a failed run with a recorded error code.
COMPLETED_REASONS = frozenset({TerminationReason.CONSENSUS_REACHED, TerminationReason.NO_CONSENSUS})


class DebateCreate(BaseModel):
    """Request to start one bounded debate. Round, token and deadline budgets are explicit and capped server-side."""

    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(pattern=TENANT_PATTERN, examples=["learning-lab"])
    caller_id: str = Field(pattern=CALLER_PATTERN, examples=["local-operator"])
    purpose: str = Field(min_length=5, max_length=200, examples=["Decide a travel-policy exception"])
    question: str = Field(
        min_length=10, max_length=500, examples=["Should a remote contractor get a first-class flight exception?"]
    )
    scenario: str = Field(default="unanimous-first-round", pattern=r"^[a-z0-9-]{3,64}$", examples=["converge-by-round-two"])
    max_rounds: int = Field(default=3, ge=1, le=MAX_ROUNDS_CAP, description="Hard cap on debate rounds.")
    consensus_threshold: float = Field(
        default=0.66, ge=0.5, le=1.0, description="Share of debaters that must back the leading option."
    )
    token_budget: int = Field(default=6000, ge=500, le=20000, description="Maximum debater model tokens.")
    deadline_seconds: float = Field(default=10.0, ge=1.0, le=30.0, description="Wall-clock deadline for the debate.")
    max_retries: int = Field(default=2, ge=0, le=3, description="Retries per debater call after the first attempt.")
    correlation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._-]{1,64}$")


class DebateLimits(BaseModel):
    max_rounds: int
    consensus_threshold: float
    token_budget: int
    deadline_seconds: float
    max_retries: int


class DebateUsage(BaseModel):
    rounds: int = 0
    debater_calls: int = 0
    retries: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    invalid_positions: int = 0
    injection_flags: int = 0
    elapsed_ms: int = 0


class PositionView(BaseModel):
    """One debater's position in one round. Rationale is sanitised untrusted text, shown as data."""

    debater: str
    round: int
    status: Literal["valid", "invalid", "abstained"]
    option: str | None = None
    confidence: float | None = None
    rationale: str = ""
    citations: list[str] = []
    problems: list[str] = []
    trust: Literal["untrusted"] = "untrusted"


class FlagView(BaseModel):
    """A disagreement the scorer noticed. Unresolved flags remain when the debate ends without consensus."""

    debater: str
    kind: Literal["dissent", "split", "invalid", "abstained", "uncited"]
    detail: str


class ConsensusView(BaseModel):
    round: int
    leader: str | None
    leader_votes: int
    debaters: int
    score: float
    threshold: float
    reached: bool
    tie: bool
    revisions: list[str] = []
    flags: list[FlagView] = []


class RoundView(BaseModel):
    round: int
    positions: list[PositionView]
    consensus: ConsensusView | None = None


class DebateView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    tenant_id: str
    caller_id: str
    purpose: str
    scenario: str
    question_preview: str
    options: list[str] = []
    status: Literal["queued", "running", "completed", "failed"]
    termination_reason: TerminationReason | None = None
    error_code: str | None = None
    error_message: str | None = None
    verdict: Verdict | None = None
    verdict_option: str | None = None
    final_score: float | None = None
    rounds: list[RoundView] = []
    unresolved: list[FlagView] = []
    citations: list[str] = []
    limits: DebateLimits
    usage: DebateUsage
    estimated_cost_usd: float
    idempotency_key: str | None = None
    correlation_id: str
    trace_id: str
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    policy_version: str = POLICY_VERSION


class EventView(BaseModel):
    """One step of the debate: a round start, a debater attempt, a consensus score, a guard or the verdict."""

    seq: int
    span_id: str
    kind: Literal["round", "debater", "consensus", "guard", "verdict"]
    actor: str
    subject: str
    outcome: Literal["ok", "invalid", "retried", "timeout", "unknown", "reached", "not_reached", "denied", "recorded", "cancelled", "error"]
    summary: str
    detail: dict[str, Any] = {}
    offset_ms: int
    duration_ms: int
    created_at: datetime


class DebaterView(BaseModel):
    name: str
    description: str
    stance: str
    may_abstain: bool


class ScenarioView(BaseModel):
    name: str
    version: str
    description: str
    sample_question: str
    options: list[str]
    expected_reason: TerminationReason
    expected_verdict: Verdict | None
    fault_scripted: bool


class EvidenceItem(BaseModel):
    """Tenant corpus item. Text is untrusted data that debaters cite by id."""

    id: str
    title: str
    text: str


class OpsSummary(BaseModel):
    window: str
    debates_total: int
    debates_running: int
    by_reason: dict[str, int]
    latency_ms: dict[str, float]
    verdicts: dict[str, int]
    average_rounds: float
    round_limit_stops: int
    debater_retries: int
    invalid_positions: int
    injection_flags: int
    tokens_total: int
    estimated_cost_usd: float


class Position(BaseModel):
    """Shape of a debater's model output. Unknown keys (including tenant_id, caller_id, role) are rejected."""

    model_config = ConfigDict(extra="forbid")
    option: str | None = Field(default=None, max_length=40)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    rationale: str = Field(default="", max_length=600)
    citations: list[str] = Field(default_factory=list, max_length=4)


class ErrorBody(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str


class SessionView(BaseModel):
    tenant_id: str
    caller_id: str
    role: Role
    provider: str
    fault_injection: bool
    policy_version: str
    api_version: str = API_VERSION


class CancelResponse(BaseModel):
    debate_id: str
    cancel_requested: bool
    status: str


class ComparisonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str = Field(pattern=TENANT_PATTERN)
    caller_id: str = Field(pattern=CALLER_PATTERN)
    purpose: str = Field(min_length=5, max_length=200)
    dataset_version: Literal["p29-comparison-v1"] = COMPARISON_VERSION
    seed: int = Field(default=29, ge=0, le=2147483647, strict=True)
    max_rounds: int = Field(default=3, ge=1, le=MAX_ROUNDS_CAP)
    consensus_threshold: float = Field(default=0.66, ge=0.5, le=1)
    token_budget: int = Field(default=20000, ge=500, le=20000, description="Total token allowance per strategy across all questions.")
    deadline_seconds: float = Field(default=10, ge=1, le=30, description="Wall-clock allowance per strategy across all questions.")
    max_retries: int = Field(default=2, ge=0, le=3)


class ComparisonQuestion(BaseModel):
    id: str
    scenario: str
    question: str
    reference_option: str


class ComparisonDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["p29-comparison-v1"]
    description: str
    questions: list[ComparisonQuestion] = Field(min_length=1, max_length=8)


class ComparisonCase(BaseModel):
    question_id: str
    reference_option: str
    option: str | None
    correct: bool
    status: Literal["completed", "failed"]
    termination_reason: TerminationReason
    disagreement: bool | None
    usage: DebateUsage
    usage_complete: bool
    latency_ms: float = Field(ge=0)
    rounds: list[RoundView]
    events: list[EventView]


class StrategyScorecard(BaseModel):
    strategy: Strategy
    questions: int
    correct: int
    correctness: float = Field(ge=0, le=1)
    disagreement_questions: int
    observed_questions: int
    disagreement_rate: float | None = Field(default=None, ge=0, le=1)
    failed_questions: int
    reported_tokens: int = Field(ge=0)
    usage_complete: bool
    estimated_cost_usd: float = Field(ge=0)
    cases: list[ComparisonCase]


class ComparisonReport(BaseModel):
    dataset_version: str
    dataset_sha256: str
    provider: str
    seed: int
    seed_scope: Literal["question_order_only"] = "question_order_only"
    question_order: list[str]
    settings: ComparisonCreate
    scorecards: list[StrategyScorecard] = Field(min_length=3, max_length=3)


class ComparisonView(BaseModel):
    id: str
    tenant_id: str
    caller_id: str
    purpose: str
    status: Literal["queued", "running", "completed", "failed"]
    report: ComparisonReport | None = None
    error_code: str | None = None
    trace_id: str
    created_at: datetime
    finished_at: datetime | None = None
