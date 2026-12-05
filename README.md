# P29 | Debate and Consensus Evaluator

Three debater roles (proponent, skeptic, verifier) argue a question over a bounded number of rounds. A pure
consensus scorer measures agreement after every round and flags unresolved disagreements. The verdict is either
`consensus_reached` with an option, or `no_consensus` at the round limit with the open disagreements listed.

## Run with Docker Compose (primary path)

```bash
cp .env.example .env        # then replace every key and password with random values (openssl rand -hex 32)
docker compose up --build -d
curl -s http://127.0.0.1:5229/api/v1/session -H "X-API-Key: $(grep ^P29_OPERATOR_KEY .env | cut -d= -f2)"
```

- UI: http://127.0.0.1:5229 (connect with `P29_OPERATOR_KEY` from `.env`)
- API docs: http://127.0.0.1:5229/docs (proxied to the API; the API container is not published)
- Readiness: http://127.0.0.1:5229/health/ready (proxied)
- Tests in containers: `docker compose --profile test run --rm tests` and `docker compose --profile test run --rm ui-tests`

**Historical status:** The initial build used native verification because Docker was unresponsive.
This historical statement does not describe later Compose campaigns; see
[docs/verification.md](docs/verification.md).

## Matched strategy comparison

Open **Strategy Comparison** after connecting. It evaluates the same four versioned teaching questions with:

- **Single agent:** one validated proponent response, no peer context.
- **Debate:** all three roles, previous-round peer context, and the configured round cap.
- **Independent vote:** one isolated response per role, no peer context or later-round revisions.

Every strategy receives the same total token allowance and deadline for the entire dataset.
The seed controls question order only, not live Azure model sampling. Dataset fingerprints include
reference labels, scenario scripts and the shared evidence corpus.

Correctness is the fraction of all questions whose final decision matches the curated reference label;
missing/failed answers count as incorrect. Disagreement is the fraction of observed questions with
more than one distinct valid final-round position. Single-agent disagreement is necessarily zero.
Reported token counts and estimated costs are not billing guarantees; failed calls flag incomplete usage.
The fixture scripts intentionally illustrate different outcomes, not an independent quality benchmark.

| API | Contract |
| --- | --- |
| `GET /api/v1/comparison-dataset` | Version, questions and teaching reference labels |
| `POST /api/v1/comparisons` | Operator-only; requires `Idempotency-Key`; 202 queued, 200 replay, 409 changed-body conflict |
| `GET /api/v1/comparisons?limit=10` | Tenant-scoped persisted history; limit 1-20 |
| `GET /api/v1/comparisons/{id}` | Three scorecards, per-question outcomes, usage and event evidence; foreign IDs return 404 |

Swagger and the UI's live API Explorer document these operations. Code Explained includes the
comparison evaluator. Persistence is additive: startup creates `comparisons_v1` without deleting
existing debates or volumes. Interrupted comparisons become failed with `RUN_INTERRUPTED`.

## Screenshots

![Matched strategy comparison](docs/screenshots/strategy-comparison.png)

| Debate Lab: split debate, no consensus | Animated debate: convergence in round two |
|---|---|
| ![Debate Lab](docs/screenshots/debate-lab.png) | ![Animated debate](docs/screenshots/animated-debate.png) |

| Injected instruction removed and counted | Transient timeout recovered by retry |
|---|---|
| ![Injection](docs/screenshots/injection-removed.png) | ![Retries](docs/screenshots/budgets-and-retries.png) |

| Lost reply reported as unknown outcome | Debates history and event trail |
|---|---|
| ![Unknown](docs/screenshots/unknown-outcome.png) | ![Trace](docs/screenshots/debates-trace.png) |

| Operations | Knowledge Base |
|---|---|
| ![Operations](docs/screenshots/operations.png) | ![About](docs/screenshots/knowledge-base.png) |

| Code Explained | API Explorer |
|---|---|
| ![Code](docs/screenshots/code-explained.png) | ![API](docs/screenshots/api-explorer.png) |

| Check My Understanding | Phone width |
|---|---|
| ![Quiz](docs/screenshots/understanding.png) | ![Mobile](docs/screenshots/mobile.png) |

## What it does

1. Each round, the proponent, skeptic and verifier answer once. Peer positions from the previous round are shown as
   untrusted data, so a debater can revise.
2. Every proposal is validated before it counts: schema (extra fields such as `tenant_id` are rejected), a listed
   option, cited ids that exist in the tenant corpus, and role rules (the skeptic must give a reason, the verifier must
   cite evidence to vote). Invalid positions are recorded and do not count as votes.
3. The scorer (`backend/app/consensus/scorer.py`) computes `score = votes for the leader / debaters`. Invalid and
   abstained positions stay in the denominator. A tie has no leader and never reaches consensus.
4. Consensus at or above the threshold (default 0.66, so two of three) ends the debate. Otherwise the next round runs,
   up to `max_rounds` (1 to 5). At the limit the verdict is `no_consensus` and the unresolved flags are kept.
5. Budgets and failures are bounded: a token reserve is checked before each call, each debater attempt has a timeout,
   retries are capped, a lost reply ends the debate as `unknown_outcome` without a retry, and cancellation is checked at
   every round checkpoint.

## Architecture

LangGraph graph: `debate_round` -> `score_round` -> (`debate_round` | `finish`). Details, the event model and the
data flow are in [docs/architecture.md](docs/architecture.md). The design decision is in
[docs/ADR/0001-bounded-rounds-and-consensus-scoring.md](docs/ADR/0001-bounded-rounds-and-consensus-scoring.md).

| Path | Role |
|---|---|
| `backend/app/debaters/{proponent,skeptic,verifier}.py` | One file per debater role: prompt, abstention rule, role check |
| `backend/app/consensus/scorer.py` | Pure consensus scorer: score, threshold, ties, revisions, flags |
| `backend/app/debate/` | LangGraph state, nodes, graph wiring and the runner with the hard deadline guard |
| `backend/app/providers/` | `FixtureDebater` (default, scripted, offline) and `AzureOpenAIDebater` (optional) |
| `backend/app/fixtures/` | Versioned scenarios (`scenarios.json`) and the evidence corpus (`corpus.json`) |
| `frontend/src/` | React UI: animated stage, round timeline, Knowledge Base, quiz, API Explorer |

## Local run without Docker (what was verified here)

Requirements: Python 3.11+, Node 22+, PostgreSQL 16 (any local instance works).

```bash
# Backend (from backend/)
python3 -m venv .venv && .venv/bin/pip install -e '.[test]'
export DATABASE_URL=postgresql+asyncpg://p29:<password>@127.0.0.1:55453/p29
export AUTH_KEYS='{"<steward key>":{"tenant_id":"learning-lab","caller_id":"local-steward","role":"steward"}}'
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8229

# UI (from frontend/): the dev or preview server proxies /api to 8229
npm ci && npm run build
P29_API_PORT=8229 node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port 5229
```

Tests:

```bash
# Backend: needs an isolated database whose name starts with p29_test
TEST_DATABASE_URL=postgresql+asyncpg://p29:<password>@127.0.0.1:55453/p29_test .venv/bin/python -m pytest -q
# Frontend
node node_modules/typescript/bin/tsc --noEmit && node node_modules/vitest/vitest.mjs run
# End to end (API and UI running; P29_OPERATOR_KEY set)
node node_modules/@playwright/test/cli.js test
```

## Security

- Every route except health requires `X-API-Key`. Tenant and caller come from the credential, never from the body
  or from model output. Roles: reader (read), operator (start and cancel), steward (metrics).
- Other tenants' debates return 404, the same as a missing debate.
- Evidence, peer positions and rationales are untrusted. Instruction-like sentences are removed and counted, and the
  UI renders them as text only.
- Secrets: `.env` is gitignored and holds local random keys. `.env.example` has placeholders only.
- Threat model: [security/threat-model.md](security/threat-model.md).

## Troubleshooting

- `CAPACITY_EXHAUSTED` (429): more than `MAX_CONCURRENT_DEBATES` debates are running. Wait for one to finish.
- `AUTHENTICATION_REQUIRED` (401): the key is missing or does not match `AUTH_KEYS`. Keys must be at least 32
  characters and must not start with `replace-`.
- `DATABASE_UNAVAILABLE` on `/health/ready`: check the Postgres URL and that the database exists.
- `budget_exhausted` on an early round: raise `token_budget`. The reserve is checked before each call.
- Vitest fails with jsdom errors when the path contains `:`: run it from a copy without the colon (see
  [docs/verification.md](docs/verification.md)).

## Known limitations and deferred controls

- Live Azure OpenAI was **not verified**. The debaters run from the scripted fixture by default.
- Debates are not resumed after a restart; they are marked `failed` with `RUN_INTERRUPTED`.
- Comparison labels are curated fixtures; no independent human or live Azure quality benchmark is claimed.
- No load test. The latency figures come from short local runs only.
- No authentication beyond static API keys, no key rotation, no per-tenant quotas.
- Azure deployment is a Bicep template that was not deployed.

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
Browser scenarios are not part of this project's baseline CI gate.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p29
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
