"""FastAPI application. Every route except health requires X-API-Key; tenant and caller come from the credential."""

import hashlib
import hmac
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .config import Settings
from .comparison import dataset, execute_comparison
from .contracts import (
    API_VERSION,
    POLICY_VERSION,
    CancelResponse,
    ComparisonCreate,
    ComparisonDataset,
    ComparisonView,
    DebateCreate,
    DebateLimits,
    DebateUsage,
    DebaterView,
    ErrorResponse,
    EventView,
    EvidenceItem,
    OpsSummary,
    Principal,
    Role,
    ScenarioView,
    SessionView,
    DebateView,
    role_at_least,
)
from .db import create_engine_for, database_ready, initialize_schema
from .debate.deps import DebateDeps
from .debate.runner import DebateRunner
from .debaters import DEBATERS
from .errors import DomainError
from .fixtures import load_json
from .providers import build_debater
from .store import DebateStore
from .telemetry import configure_tracing

logger = logging.getLogger("p29")
APP_ROOT = Path(__file__).resolve().parent
api_key = APIKeyHeader(name="X-API-Key", auto_error=False)
DebateId = Annotated[str, PathParam(min_length=36, max_length=36, pattern=r"^[0-9a-f-]{36}$")]

# Allowlisted source for the Code Explained tab. Configuration and secrets are deliberately absent.
CODE_MODULES: dict[str, str] = {
    "comparison": "comparison.py",
    "graph": "debate/graph.py",
    "nodes": "debate/nodes.py",
    "runner": "debate/runner.py",
    "scorer": "consensus/scorer.py",
    "proponent": "debaters/proponent.py",
    "skeptic": "debaters/skeptic.py",
    "verifier": "debaters/verifier.py",
    "debater-base": "debaters/base.py",
    "fixture": "providers/fixture.py",
    "untrusted": "untrusted.py",
    "budget": "budget.py",
    "store": "store.py",
    "api": "main.py",
}


async def authenticate(request: Request, key: Annotated[str | None, Depends(api_key)]) -> Principal:
    if key:
        for configured, principal in request.app.state.settings.auth_keys.items():
            if hmac.compare_digest(key, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


Identity = Annotated[Principal, Depends(authenticate)]
IdempotencyKey = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[\w.-]+$")
]


def require(principal: Principal, role: str) -> None:
    if not role_at_least(principal.role, role):
        raise DomainError(403, "ROLE_REQUIRED", f"This action needs role {role}")


def same_identity(tenant_id: str, caller_id: str, principal: Principal) -> None:
    if tenant_id != principal.tenant_id or caller_id != principal.caller_id:
        raise DomainError(403, "IDENTITY_MISMATCH", "Tenant and caller must match the API key")


def redact(text: str) -> str:
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "[email]", text)


def percentile(values: list[float], pct: int) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(pct / 100 * len(ordered) + 0.5) - 1))
    return round(ordered[index], 1)


def to_debate_view(row: dict[str, Any]) -> DebateView:
    return DebateView.model_validate(
        {
            "id": row["id"],
            "tenant_id": row["tenant_id"],
            "caller_id": row["caller_id"],
            "purpose": row["purpose"],
            "scenario": row["scenario"],
            "question_preview": row["question_preview"],
            "options": row["options"] or [],
            "status": row["status"],
            "termination_reason": row["termination_reason"],
            "error_code": row["error_code"],
            "error_message": row["error_message"],
            "verdict": row["verdict"],
            "verdict_option": row["verdict_option"],
            "final_score": row["final_score"],
            "rounds": row["rounds"] or [],
            "unresolved": row["unresolved"] or [],
            "citations": row["citations"] or [],
            "limits": DebateLimits(**row["limits"]).model_dump(),
            "usage": DebateUsage(**(row["usage"] or {})).model_dump(),
            "estimated_cost_usd": row["estimated_cost_usd"],
            "idempotency_key": row["idempotency_key"],
            "correlation_id": row["correlation_id"],
            "trace_id": row["trace_id"],
            "cancel_requested": row["cancel_requested"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "policy_version": POLICY_VERSION,
        }
    )


def create_app(settings: Settings | None = None, debater: Any | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configured = settings or Settings.from_env()
        engine = create_engine_for(configured.database_url)
        store = DebateStore(engine)
        deps = DebateDeps(
            sink=store,
            model=debater or build_debater(configured),
            attempt_timeout_seconds=configured.attempt_timeout_seconds,
            backoff_base_seconds=configured.backoff_base_seconds,
        )
        app.state.settings = configured
        app.state.engine = engine
        app.state.store = store
        app.state.deps = deps
        app.state.runner = DebateRunner(
            deps, store, configured.max_concurrent_debates, configured.cost_per_1k_tokens_usd
        )
        tracing = configure_tracing()
        try:
            await initialize_schema(engine)
            interrupted = await store.reconcile_interrupted()
            if interrupted:
                logger.warning("reconciled_interrupted_debates count=%s", interrupted)
            yield
        finally:
            await app.state.runner.cancel_all()
            await engine.dispose()
            if tracing:
                tracing.shutdown()

    app = FastAPI(
        title="P29 | Debate and Consensus Evaluator",
        version="1.0.0",
        description=(
            "Three debater roles (proponent, skeptic, verifier) argue over a question for a bounded number of rounds. "
            "A pure consensus scorer measures agreement after every round and flags unresolved disagreements. The "
            "verdict is consensus_reached or no_consensus. Every request requires X-API-Key; tenant and caller come "
            "from the credential, never from model output. Each debate returns its rounds, positions, scores and an "
            "ordered event trail. Starts accept an Idempotency-Key."
        ),
        lifespan=lifespan,
        responses={code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 422, 429, 503)},
        swagger_ui_parameters={"persistAuthorization": False},
    )

    @app.middleware("http")
    async def correlation(request: Request, call_next):
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def error_response(request: Request, status: int, code: str, message: str):
        return JSONResponse(
            status_code=status,
            content={
                "error": {"code": code, "message": message},
                "request_id": getattr(request.state, "request_id", str(uuid4())),
            },
        )

    @app.exception_handler(DomainError)
    async def domain_error(request: Request, exc: DomainError):
        logger.warning("request_rejected code=%s request_id=%s", exc.code, request.state.request_id)
        return error_response(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo request values: they can contain personal data.
        fields = ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
        return error_response(request, 422, "VALIDATION_FAILED", f"Invalid fields: {fields}")

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        logger.error("request_failed type=%s request_id=%s", type(exc).__name__, request.state.request_id)
        return error_response(request, 500, "INTERNAL_FAILURE", "See server logs using request_id")

    @app.get("/health/live", tags=["Operations"], summary="Process liveness")
    async def live() -> dict[str, str]:
        return {"status": "alive", "version": "1.0.0", "api_version": API_VERSION}

    @app.get("/health/ready", tags=["Operations"], summary="Database readiness")
    async def ready(request: Request) -> dict[str, str]:
        try:
            if not await database_ready(request.app.state.engine):
                raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready")
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            logger.error("readiness_failed type=%s", type(exc).__name__)
            raise DomainError(503, "DATABASE_UNAVAILABLE", "Database is not ready") from exc
        return {"status": "ready"}

    @app.get(
        "/api/v1/session",
        tags=["Session"],
        summary="Authenticated identity and runtime mode",
        response_model=SessionView,
    )
    async def session(request: Request, principal: Identity) -> SessionView:
        return SessionView(
            tenant_id=principal.tenant_id,
            caller_id=principal.caller_id,
            role=principal.role,
            provider=request.app.state.settings.provider,
            fault_injection=request.app.state.settings.fault_injection,
            policy_version=POLICY_VERSION,
        )

    @app.get("/metrics", tags=["Operations"], summary="Steward-only Prometheus metrics")
    async def metrics(principal: Identity) -> Response:
        if principal.role != Role.STEWARD:
            raise DomainError(403, "STEWARD_REQUIRED", "Metrics require a steward identity")
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.get("/api/v1/code/{module}", tags=["Learning"], summary="Allowlisted source for Code Explained")
    async def code(module: str, principal: Identity) -> dict[str, str]:
        relative = CODE_MODULES.get(module)
        if relative is None:
            raise DomainError(404, "MODULE_NOT_ALLOWED", "Module is not on the learning allowlist")
        return {
            "module": module,
            "path": f"backend/app/{relative}",
            "source": (APP_ROOT / relative).read_text(encoding="utf-8"),
        }

    @app.get(
        "/api/v1/comparison-dataset",
        tags=["Comparison"],
        summary="Versioned teaching questions and reference labels for all three strategies",
        response_model=ComparisonDataset,
    )
    async def comparison_dataset(principal: Identity) -> ComparisonDataset:
        return dataset()

    @app.post(
        "/api/v1/comparisons",
        tags=["Comparison"],
        summary="Compare single-agent, debate and independent-vote strategies on one dataset",
        description=(
            "Operator-only. Requires Idempotency-Key. Returns 202 while a matched comparison runs; identical "
            "replay returns 200 and changed same-key input returns 409. Every strategy receives the same total "
            "token/deadline allowance and seeded question order. Seed does not control live model sampling. "
            "Correctness uses curated teaching labels, not an independent production benchmark."
        ),
        status_code=202,
        response_model=ComparisonView,
        responses={200: {"model": ComparisonView, "description": "Idempotent comparison replay"}},
    )
    async def create_comparison(
        request: Request, response: Response, body: ComparisonCreate, principal: Identity,
        idempotency_key: IdempotencyKey,
    ) -> ComparisonView:
        require(principal, "operator")
        same_identity(body.tenant_id, body.caller_id, principal)
        if idempotency_key is None:
            raise DomainError(422, "IDEMPOTENCY_KEY_REQUIRED", "Comparison requires Idempotency-Key")
        store = request.app.state.store
        fingerprint = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()

        def replay(existing: dict[str, Any]) -> ComparisonView:
            if existing["fingerprint"] != fingerprint:
                raise DomainError(409, "IDEMPOTENCY_CONFLICT", "This key was used with a different request")
            response.status_code = 200
            return ComparisonView.model_validate(existing)

        existing = await store.find_comparison(principal.tenant_id, idempotency_key)
        if existing is not None:
            return replay(existing)
        runner = request.app.state.runner
        if runner.active >= runner.max_concurrent:
            raise DomainError(429, "CAPACITY_EXHAUSTED", "Too many executions are active")
        row = {
            "id": str(uuid4()), "tenant_id": principal.tenant_id, "caller_id": principal.caller_id,
            "purpose": body.purpose, "idempotency_key": idempotency_key, "fingerprint": fingerprint,
            "status": "queued", "trace_id": uuid4().hex, "created_at": datetime.now(UTC),
        }
        try:
            await store.insert_comparison(row)
        except IntegrityError:
            existing = await store.find_comparison(principal.tenant_id, idempotency_key)
            if existing is None:
                raise
            return replay(existing)
        try:
            runner.submit_work(lambda: execute_comparison(
                store, request.app.state.deps, row["id"], body, request.app.state.settings.cost_per_1k_tokens_usd,
            ))
        except DomainError:
            await store.update_comparison(
                row["id"], status="failed", error_code="CAPACITY_EXHAUSTED", finished_at=datetime.now(UTC),
            )
            raise
        return ComparisonView.model_validate(row)

    @app.get(
        "/api/v1/comparisons", tags=["Comparison"], summary="List this tenant's recent comparisons",
        response_model=list[ComparisonView],
    )
    async def list_comparisons(
        request: Request, principal: Identity, limit: Annotated[int, Query(ge=1, le=20)] = 10,
    ) -> list[ComparisonView]:
        return [ComparisonView.model_validate(row) for row in await request.app.state.store.list_comparisons(
            principal.tenant_id, limit,
        )]

    @app.get(
        "/api/v1/comparisons/{comparison_id}", tags=["Comparison"],
        summary="Comparison scorecards, per-question decisions, token usage and event evidence",
        response_model=ComparisonView,
    )
    async def get_comparison(request: Request, comparison_id: UUID, principal: Identity) -> ComparisonView:
        row = await request.app.state.store.get_comparison(principal.tenant_id, str(comparison_id))
        if row is None:
            raise DomainError(404, "COMPARISON_NOT_FOUND", "No comparison with that id in this tenant")
        return ComparisonView.model_validate(row)

    @app.get(
        "/api/v1/debaters",
        tags=["Capabilities"],
        summary="The three debater roles and whether each may abstain",
        response_model=list[DebaterView],
    )
    async def debaters(principal: Identity) -> list[dict[str, Any]]:
        return [
            {"name": spec.name, "description": spec.description, "stance": spec.stance, "may_abstain": spec.may_abstain}
            for spec in DEBATERS
        ]

    @app.get(
        "/api/v1/scenarios",
        tags=["Capabilities"],
        summary="Versioned scenarios and the verdict or reason each should produce",
        response_model=list[ScenarioView],
    )
    async def scenarios(principal: Identity) -> list[dict[str, Any]]:
        catalogue = load_json("scenarios.json")
        return [
            {
                "name": name,
                "version": catalogue["version"],
                "description": item["description"],
                "sample_question": item["sample_question"],
                "options": item["options"],
                "expected_reason": item["expected_reason"],
                "expected_verdict": item["expected_verdict"],
                "fault_scripted": "faults" in item,
            }
            for name, item in catalogue["scenarios"].items()
        ]

    @app.get(
        "/api/v1/corpus",
        tags=["Capabilities"],
        summary="Evidence corpus that debaters cite by id (untrusted data)",
        response_model=list[EvidenceItem],
    )
    async def corpus(principal: Identity) -> list[dict[str, str]]:
        return load_json("corpus.json")["items"]

    @app.post(
        "/api/v1/debates",
        tags=["Debates"],
        summary="Start one bounded debate",
        description=(
            "Creates a debate and runs it in the background. Returns 202 with status queued. A repeated "
            "Idempotency-Key with the same body returns 200 and the existing debate. A repeated key with a different "
            "body returns 409. Operator role is required."
        ),
        status_code=202,
        response_model=DebateView,
        responses={
            200: {"model": DebateView, "description": "Idempotent replay of an existing debate"},
            409: {"model": ErrorResponse},
        },
    )
    async def create_debate(
        request: Request,
        response: Response,
        body: DebateCreate,
        principal: Identity,
        idempotency_key: IdempotencyKey = None,
    ) -> DebateView:
        require(principal, "operator")
        same_identity(body.tenant_id, body.caller_id, principal)
        app_state = request.app.state
        catalogue = load_json("scenarios.json")["scenarios"]
        if body.scenario not in catalogue:
            raise DomainError(404, "SCENARIO_NOT_FOUND", "No scenario with that name")
        fingerprint = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
        store: DebateStore = app_state.store
        if idempotency_key:
            existing = await store.find_by_idempotency(principal.tenant_id, idempotency_key)
            if existing:
                if existing["fingerprint"] != fingerprint:
                    raise DomainError(409, "IDEMPOTENCY_CONFLICT", "This key was used with a different request")
                response.status_code = 200
                return to_debate_view(existing)
        runner: DebateRunner = app_state.runner
        if runner.active >= runner.max_concurrent:
            raise DomainError(429, "CAPACITY_EXHAUSTED", "Too many debates are active. Retry after one finishes.")
        now = datetime.now(UTC)
        debate_id = str(uuid4())
        limits = DebateLimits(
            max_rounds=body.max_rounds,
            consensus_threshold=body.consensus_threshold,
            token_budget=body.token_budget,
            deadline_seconds=body.deadline_seconds,
            max_retries=body.max_retries,
        )
        scenario = catalogue[body.scenario]
        row = {
            "id": debate_id,
            "tenant_id": principal.tenant_id,
            "caller_id": principal.caller_id,
            "role": principal.role.value,
            "purpose": body.purpose,
            "scenario": body.scenario,
            "question_hash": hashlib.sha256(body.question.encode()).hexdigest(),
            "question_preview": redact(body.question)[:120],
            "options": scenario["options"],
            "status": "queued",
            "limits": limits.model_dump(),
            "usage": DebateUsage().model_dump(),
            "rounds": [],
            "unresolved": [],
            "citations": [],
            "idempotency_key": idempotency_key,
            "fingerprint": fingerprint,
            "correlation_id": body.correlation_id or request.state.request_id,
            "trace_id": uuid4().hex,
            "created_at": now,
            "updated_at": now,
        }
        try:
            await store.insert_debate(row)
        except IntegrityError as exc:
            existing = await store.find_by_idempotency(principal.tenant_id, idempotency_key or "")
            if existing and existing["fingerprint"] == fingerprint:
                response.status_code = 200
                return to_debate_view(existing)
            raise DomainError(409, "IDEMPOTENCY_CONFLICT", "This key was used with a different request") from exc
        try:
            runner.submit(row, body.question, scenario)
        except DomainError:
            await store.update_debate(
                debate_id, status="failed", termination_reason="internal_failure",
                error_code="CAPACITY_EXHAUSTED", finished_at=datetime.now(UTC),
            )
            raise DomainError(429, "CAPACITY_EXHAUSTED", "Too many debates are active. Retry after one finishes.") from None
        created = await store.get_debate(principal.tenant_id, debate_id)
        return to_debate_view(created or row)

    @app.get("/api/v1/debates", tags=["Debates"], summary="List this tenant's recent debates", response_model=list[DebateView])
    async def list_debates(request: Request, principal: Identity, limit: int = 20) -> list[DebateView]:
        rows = await request.app.state.store.list_debates(principal.tenant_id, min(max(limit, 1), 100))
        return [to_debate_view(row) for row in rows]

    async def tenant_debate(request: Request, principal: Principal, debate_id: str) -> dict[str, Any]:
        row = await request.app.state.store.get_debate(principal.tenant_id, debate_id)
        if row is None:  # another tenant's debate is indistinguishable from a missing one
            raise DomainError(404, "DEBATE_NOT_FOUND", "No debate with that id in this tenant")
        return row

    @app.get(
        "/api/v1/debates/{debate_id}",
        tags=["Debates"],
        summary="Get one debate: rounds, positions, consensus scores and the verdict",
        response_model=DebateView,
    )
    async def get_debate(request: Request, debate_id: DebateId, principal: Identity) -> DebateView:
        return to_debate_view(await tenant_debate(request, principal, debate_id))

    @app.get(
        "/api/v1/debates/{debate_id}/events",
        tags=["Debates"],
        summary="Ordered round, debater, consensus, guard and verdict events",
        response_model=list[EventView],
    )
    async def get_events(request: Request, debate_id: DebateId, principal: Identity) -> list[dict[str, Any]]:
        await tenant_debate(request, principal, debate_id)
        return await request.app.state.store.list_events(debate_id)

    @app.post(
        "/api/v1/debates/{debate_id}/cancel",
        tags=["Debates"],
        status_code=202,
        summary="Request cancellation at the next round checkpoint",
        response_model=CancelResponse,
    )
    async def cancel_debate(request: Request, debate_id: DebateId, principal: Identity) -> CancelResponse:
        require(principal, "operator")
        row = await tenant_debate(request, principal, debate_id)
        if row["status"] in {"completed", "failed"}:
            raise DomainError(409, "DEBATE_TERMINAL", "The debate has already finished")
        updated = await request.app.state.store.request_cancel(principal.tenant_id, debate_id)
        return CancelResponse(debate_id=debate_id, cancel_requested=True, status=(updated or row)["status"])

    @app.get(
        "/api/v1/ops/summary",
        tags=["Operations"],
        summary="Tenant operational summary over 24 hours",
        response_model=OpsSummary,
    )
    async def ops_summary(request: Request, principal: Identity) -> OpsSummary:
        store: DebateStore = request.app.state.store
        rows = await store.debates_since(principal.tenant_id, hours=24)
        reasons: dict[str, int] = {}
        verdicts: dict[str, int] = {"consensus_reached": 0, "no_consensus": 0}
        durations: list[float] = []
        rounds: list[int] = []
        totals = {"retries": 0, "invalid": 0, "injection": 0, "tokens": 0}
        cost = 0.0
        for row in rows:
            usage = DebateUsage(**(row["usage"] or {}))
            totals["retries"] += usage.retries
            totals["invalid"] += usage.invalid_positions
            totals["injection"] += usage.injection_flags
            totals["tokens"] += usage.tokens_in + usage.tokens_out
            if usage.rounds:
                rounds.append(usage.rounds)
            cost += row.get("estimated_cost_usd") or 0.0
            if row["verdict"]:
                verdicts[row["verdict"]] += 1
            reason = row["termination_reason"]
            if reason:
                reasons[reason] = reasons.get(reason, 0) + 1
                if row["started_at"] and row["finished_at"]:
                    durations.append((row["finished_at"] - row["started_at"]).total_seconds() * 1000)
        return OpsSummary(
            window="24h",
            debates_total=len(rows),
            debates_running=sum(1 for row in rows if row["status"] in {"queued", "running"}),
            by_reason=reasons,
            latency_ms={
                "p50": percentile(durations, 50),
                "p95": percentile(durations, 95),
                "p99": percentile(durations, 99),
            },
            verdicts=verdicts,
            average_rounds=round(sum(rounds) / len(rounds), 2) if rounds else 0.0,
            round_limit_stops=await store.round_limit_stops_since(principal.tenant_id, hours=24),
            debater_retries=totals["retries"],
            invalid_positions=totals["invalid"],
            injection_flags=totals["injection"],
            tokens_total=totals["tokens"],
            estimated_cost_usd=round(cost, 6),
        )

    return app


# Module-level ASGI app for uvicorn app.main:app (settings come from the environment at startup).
app = create_app()
