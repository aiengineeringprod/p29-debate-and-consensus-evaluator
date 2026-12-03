# Verification

Run date: 2026-12-03. Environment: macOS (Darwin 27), Python 3.14, Node 26, native PostgreSQL 17 on 127.0.0.1:55453.

## Results

| Check | Result |
|---|---|
| Backend pytest, full suite | **103 passed**, 0 failed (70 unit, 33 integration and adversarial) |
| Frontend `tsc --noEmit` | passed |
| Frontend Vitest | **25 passed**, 0 failed (22 logic, 3 quiz); run from a colon-free mirror copy |
| Frontend `npm run build` | passed (run in the project folder, the path with a colon) |
| Playwright end-to-end, native | 2 passed (full path with screenshots, and phone width with no horizontal overflow) |
| Screenshots | 12 captured into `docs/screenshots/` |
| OpenAPI export | `api/openapi.json`, 13 paths, from the running API |
| Docker Compose | **not run** (see below) |

Docker: `timeout 15 docker info` did not return a healthy engine. Per instructions, Docker was not restarted.
`docker compose config` and `docker compose up --build -d` were not executed. The compose file and Dockerfiles were
written and reviewed, not built.

Vitest colon note: the workspace path contains a colon, so Vitest ran from a copy under the scratchpad directory.
Vite production build ran in the project folder and passed.

## Test environment

- Backend tests need `TEST_DATABASE_URL` pointing at a database whose name starts with `p29_test`. This run used a
  local native instance on port 55453.
- The API and UI were run natively: `uvicorn app.main:app` on 127.0.0.1:8229, and `vite preview` on 127.0.0.1:5229
  proxying `/api` to 8229. The fixture debaters were used throughout (`MODEL_PROVIDER=fixture`).

## PRD criteria mapped to tests

| Requirement or criterion | Evidence |
|---|---|
| FR1 validated request with tenant, caller, purpose, correlation | `unit/test_contracts.py` (bounds, unknown fields rejected); `integration/test_api.py::test_body_identity_must_match_the_credential` |
| FR2 explicit, versioned contracts | `api/openapi.json`; `test_health_and_openapi_documentation_are_served`; scenario catalogue `scenarios.json` version |
| FR3 proposals validated before use | `unit/test_positions.py` (12 cases); `adversarial/test_adversarial.py` (hostile debater, smuggled identity, unlisted option) |
| FR4 deadlines, budgets, retries, cancellation | `unit/test_outcomes.py` (retry, exhaustion, zero retries, token budget, deadline, cancel); `test_a_cancel_request_during_a_running_debate_is_honoured` |
| FR5 persisted state for idempotency and audit | `test_idempotent_replay_returns_the_same_debate_and_conflicts_on_a_different_body`; `test_events_are_ordered_and_cover...` |
| FR6 structured result with reason and error codes | `test_unanimous_debate_returns_a_consensus_verdict...`; `test_a_split_debate_ends_with_no_consensus...`; `test_exhausted_retries...`; `test_a_lost_reply...` |
| FR7 health, readiness, metrics | `test_health_and_openapi...`; `test_metrics_are_steward_only_and_ops_summary_counts_verdicts` |
| FR8 deterministic fixtures, replayable scenarios | `unit/test_round_bounds.py`, `test_the_fixture_debater_uses_the_scenario_not_the_question_text` |
| Round bounds (task) | `unit/test_round_bounds.py` (1, 2, 3 and 5 rounds run exactly; guard event); `integration` round-bound parametrised test (0 and 6 rejected, 1 and 5 accepted) |
| Consensus scoring (task) | `unit/test_scorer.py` (unanimous, 2 of 3 at 0.66 and 0.7, ties, abstentions, invalid, dissent, revisions, flags) |
| No-consensus outcome (task) | `unit/test_round_bounds.py::test_no_consensus_*`; `test_a_split_debate_ends_with_no_consensus_and_unresolved_disagreements` |
| Criterion: authorization and tenant isolation tests pass | `test_reader_can_read_but_cannot_start_a_debate`; `test_tenant_isolation_hides_another_tenants_debate`; `test_a_partner_operator_cannot_act_inside_the_learning_tenant`; `test_a_debate_cannot_be_read_by_guessing_another_tenants_id` |
| Criterion: timeout, retry and unknown-outcome behaviour demonstrated | `unit/test_outcomes.py`; `test_transient_timeout_is_retried_and_counted`; `test_a_lost_reply_reports_an_unknown_remote_outcome` |
| Criterion: at least 10 positive, negative and boundary cases | About 50 such cases across `test_contracts.py`, `test_positions.py`, `test_round_bounds.py` and `test_scorer.py` |
| Criterion: traces and metrics queryable | `/metrics` (steward) and `/api/v1/ops/summary` tested; OpenTelemetry spans are created per node and event, but **OTLP export was not verified** |
| Quiz: at least 7 questions per track, 4 tracks | `frontend/src/Quiz.test.tsx` (4 tracks, 7 or more each) |
| Animated debate UI | `frontend/src/DebateStage.tsx`; screenshot `animated-debate.png`; reduced motion shows all rounds at once |

## Not verified

- Docker Compose: not run; no image was built; `compose config` was not validated.
- Live Azure OpenAI: not reachable; the `AzureOpenAIDebater` path is untested against the service.
- Azure deployment (Bicep): not validated with `az bicep build` and not deployed.
- Restart recovery: only the reconcile-on-startup path is in code; no test kills the process mid-debate.
- Load and latency: no load test. Latency figures come only from the short local runs.
- OTLP trace export and Prometheus scraping: not connected to a collector.
- Lint (`ruff`): configured in `pyproject.toml` but not run in this build.
