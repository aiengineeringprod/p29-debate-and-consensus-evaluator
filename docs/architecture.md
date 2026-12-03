# Architecture

```text
Browser ──► nginx (ui, :5229) ──/api──► FastAPI (api, internal :8000) ──► PostgreSQL 16 (db)
                                          │
                                          └─ DebateRunner (background task per debate)
                                                └─ LangGraph: debate_round ─► score_round ─┬─► debate_round
                                                                                          └─► finish ─► END
```

## Round loop

1. `debate_round` checks cancellation and the deadline, opens the round, then asks each debater in order
   (`proponent`, `skeptic`, `verifier`). Each call is bounded by a token reserve, an attempt timeout and a retry cap.
2. Each reply is validated (`debaters/base.py`): schema, known option, known citations, role rule. Its rationale is
   sanitised (`untrusted.py`). The result is a position with status `valid`, `abstained` or `invalid`.
3. `score_round` runs the pure scorer over the round's positions, using the previous round's options for revisions.
4. If the score reaches the threshold, the debate finishes with `consensus_reached`. If the round limit is reached,
   it finishes with `no_consensus` and records the unresolved flags. Otherwise the loop continues.
5. `finish` records the verdict event. The runner persists the verdict, rounds, flags, usage and cost.

## Event model

Every step writes an ordered event (`debate_events_v1`): `round`, `debater` (ok, retried, timeout, unknown, error,
invalid), `consensus` (reached / not_reached), `guard` (for example `ROUND_LIMIT` or `TOKEN_BUDGET`), and `verdict`.
The UI derives the animation and the trail from these events and from the rounds stored on the debate.

## Contracts

- Request: `DebateCreate` (Pydantic, extra fields forbidden). Bounds: `max_rounds` 1 to 5, `consensus_threshold` 0.5
  to 1.0, `token_budget` 500 to 20000, `deadline_seconds` 1 to 30, `max_retries` 0 to 3.
- Position: `Position` (extra fields forbidden, so identity cannot be smuggled in).
- Response: `DebateView`, `RoundView`, `PositionView`, `ConsensusView`, `EventView`. The OpenAPI export is in
  `api/openapi.json`.

## Storage

`debates_v1` holds one row per debate with JSON columns for rounds, flags, options and usage. Idempotency is enforced
by `UNIQUE (tenant_id, idempotency_key)` together with a request fingerprint. Schema is created at startup and
mirrored in `deploy/init.sql`.

## Observability

OpenTelemetry spans wrap each graph node and each event (`debate.node.*`, `debate.event.*`). Prometheus counters track
debates by reason, debater attempts by outcome, rejected positions, injection flags and verdicts (`/metrics`, steward
only). `GET /api/v1/ops/summary` gives the tenant's 24-hour view.

## Model adapter

`build_debater(settings)` returns the fixture debater by default, or the Azure OpenAI debater when `MODEL_PROVIDER=azure`.
Both implement `propose(scenario, request) -> DebateResult`. Fault injection is available only in fixture mode.
