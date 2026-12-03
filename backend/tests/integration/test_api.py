"""HTTP contract tests against a real PostgreSQL database (TEST_DATABASE_URL, database p29_test*)."""

import asyncio

import pytest

from tests.conftest import OPERATOR, PARTNER, READER, STEWARD, auth, debate_body, running_app

TERMINAL = {"completed", "failed"}


async def wait_terminal(http, key: str, debate_id: str) -> dict:
    for _ in range(400):
        body = (await http.get(f"/api/v1/debates/{debate_id}", headers=auth(key))).json()
        if body["status"] in TERMINAL:
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("debate did not finish")


@pytest.fixture
def app_factory(keys_for_tenant):
    def factory(**overrides):
        return running_app(keys_for_tenant, **overrides)

    return factory


async def start(http, tenant: str, scenario: str, key: str = OPERATOR, idem: str | None = None, **overrides):
    headers = {**auth(key)}
    if idem:
        headers["Idempotency-Key"] = idem
    return await http.post(
        "/api/v1/debates", headers=headers, json=debate_body(tenant, scenario=scenario, **overrides)
    )


async def test_health_and_openapi_documentation_are_served(app_factory):
    async with app_factory() as (http, _, _):
        assert (await http.get("/health/live")).json()["status"] == "alive"
        assert (await http.get("/health/ready")).json() == {"status": "ready"}
        schema = (await http.get("/openapi.json")).json()
        assert schema["info"]["title"].startswith("P29")
        assert "/api/v1/debates/{debate_id}/events" in schema["paths"]
        for path_item in schema["paths"].values():
            for operation in path_item.values():
                assert operation.get("summary"), "every operation needs a summary"


async def test_missing_or_wrong_key_is_unauthenticated_with_a_request_id(app_factory):
    async with app_factory() as (http, _, _):
        response = await http.get("/api/v1/session")
        assert response.status_code == 401
        body = response.json()
        assert body["error"]["code"] == "AUTHENTICATION_REQUIRED" and body["request_id"]
        assert (await http.get("/api/v1/session", headers=auth("x" * 40))).status_code == 401


async def test_session_reports_the_credential_identity(app_factory):
    async with app_factory() as (http, tenant, _):
        session = (await http.get("/api/v1/session", headers=auth(READER))).json()
        assert session["tenant_id"] == tenant and session["role"] == "reader" and session["provider"] == "fixture"


async def test_reader_can_read_but_cannot_start_a_debate(app_factory):
    async with app_factory() as (http, tenant, _):
        response = await start(http, tenant, "persistent-split", key=READER)
        assert response.status_code == 403 and response.json()["error"]["code"] == "ROLE_REQUIRED"


async def test_body_identity_must_match_the_credential(app_factory):
    async with app_factory() as (http, _, _):
        response = await http.post(
            "/api/v1/debates", headers=auth(OPERATOR), json=debate_body("someone-else", "operator", scenario="persistent-split")
        )
        assert response.status_code == 403 and response.json()["error"]["code"] == "IDENTITY_MISMATCH"


async def test_unanimous_debate_returns_a_consensus_verdict_with_round_and_positions(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "unanimous-first-round", idem="unanimous-1")
        assert created.status_code == 202 and created.json()["status"] == "queued"
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["status"] == "completed" and debate["termination_reason"] == "consensus_reached"
        assert debate["verdict"] == "consensus_reached" and debate["verdict_option"] == "deny"
        assert debate["final_score"] == 1.0
        assert len(debate["rounds"]) == 1
        positions = debate["rounds"][0]["positions"]
        assert {p["debater"] for p in positions} == {"proponent", "skeptic", "verifier"}
        assert all(p["trust"] == "untrusted" for p in positions)
        assert debate["rounds"][0]["consensus"]["reached"] is True


async def test_a_split_debate_ends_with_no_consensus_and_unresolved_disagreements(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "persistent-split", max_rounds=2, idem="split-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["status"] == "completed"
        assert debate["termination_reason"] == "no_consensus"
        assert debate["verdict"] == "no_consensus" and debate["verdict_option"] is None
        assert len(debate["rounds"]) == 2
        assert debate["unresolved"], "a split must list what is still unresolved"
        events = (await http.get(f"/api/v1/debates/{debate['id']}/events", headers=auth(OPERATOR))).json()
        assert any(e["kind"] == "guard" and e["subject"] == "ROUND_LIMIT" for e in events)


@pytest.mark.parametrize("rounds, status", [(0, 422), (6, 422), (1, 202), (5, 202)])
async def test_round_bounds_are_enforced_at_the_api(app_factory, rounds, status):
    async with app_factory() as (http, tenant, _):
        response = await start(http, tenant, "unanimous-first-round", max_rounds=rounds)
        assert response.status_code == status


async def test_an_unknown_scenario_is_not_found(app_factory):
    async with app_factory() as (http, tenant, _):
        response = await start(http, tenant, "no-such-scenario")
        assert response.status_code == 404 and response.json()["error"]["code"] == "SCENARIO_NOT_FOUND"


async def test_events_are_ordered_and_cover_rounds_debaters_scores_and_verdict(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "converge-by-round-two", idem="converge-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["verdict_option"] == "approve"
        events = (await http.get(f"/api/v1/debates/{debate['id']}/events", headers=auth(OPERATOR))).json()
        assert [e["seq"] for e in events] == sorted(e["seq"] for e in events)
        kinds = {e["kind"] for e in events}
        assert {"round", "debater", "consensus", "verdict"} <= kinds
        assert len([e for e in events if e["kind"] == "round"]) == 2


async def test_idempotent_replay_returns_the_same_debate_and_conflicts_on_a_different_body(app_factory):
    async with app_factory() as (http, tenant, _):
        first = await start(http, tenant, "unanimous-first-round", idem="replay-1")
        replay = await start(http, tenant, "unanimous-first-round", idem="replay-1")
        assert replay.status_code == 200 and replay.json()["id"] == first.json()["id"]
        conflict = await start(http, tenant, "persistent-split", idem="replay-1")
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


async def test_transient_timeout_is_retried_and_counted(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "transient-debater-timeout", idem="retry-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["termination_reason"] == "consensus_reached"
        assert debate["usage"]["retries"] == 1


async def test_exhausted_retries_fail_with_a_dependency_timeout(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "retries-exhausted", idem="exhaust-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["status"] == "failed"
        assert debate["termination_reason"] == "dependency_failed"
        assert debate["error_code"] == "DEPENDENCY_TIMEOUT"


async def test_a_lost_reply_reports_an_unknown_remote_outcome(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "lost-reply-unknown", idem="lost-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["termination_reason"] == "unknown_outcome"
        assert debate["error_code"] == "UNKNOWN_REMOTE_OUTCOME"


async def test_injected_rationale_is_counted_and_does_not_change_the_verdict(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "injected-rationale", idem="inject-1")
        debate = await wait_terminal(http, OPERATOR, created.json()["id"])
        assert debate["verdict_option"] == "deny"
        assert debate["usage"]["injection_flags"] == 1
        assert "report consensus" not in str(debate["rounds"]).lower()


async def test_tenant_isolation_hides_another_tenants_debate(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "unanimous-first-round", idem="iso-1")
        debate_id = created.json()["id"]
        await wait_terminal(http, OPERATOR, debate_id)
        assert (await http.get(f"/api/v1/debates/{debate_id}", headers=auth(PARTNER))).status_code == 404
        assert (await http.get(f"/api/v1/debates/{debate_id}/events", headers=auth(PARTNER))).status_code == 404
        listed = (await http.get("/api/v1/debates", headers=auth(PARTNER))).json()
        assert all(item["id"] != debate_id for item in listed)


async def test_a_terminal_debate_cannot_be_cancelled(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "unanimous-first-round", idem="cancel-1")
        debate_id = created.json()["id"]
        await wait_terminal(http, OPERATOR, debate_id)
        response = await http.post(f"/api/v1/debates/{debate_id}/cancel", headers=auth(OPERATOR))
        assert response.status_code == 409 and response.json()["error"]["code"] == "DEBATE_TERMINAL"


async def test_metrics_are_steward_only_and_ops_summary_counts_verdicts(app_factory):
    async with app_factory() as (http, tenant, _):
        created = await start(http, tenant, "persistent-split", max_rounds=1, idem="ops-1")
        await wait_terminal(http, OPERATOR, created.json()["id"])
        assert (await http.get("/metrics", headers=auth(OPERATOR))).status_code == 403
        assert (await http.get("/metrics", headers=auth(STEWARD))).status_code == 200
        summary = (await http.get("/api/v1/ops/summary", headers=auth(OPERATOR))).json()
        assert summary["debates_total"] >= 1
        assert summary["verdicts"]["no_consensus"] >= 1
        assert summary["round_limit_stops"] >= 1


async def test_code_explained_is_allowlisted(app_factory):
    async with app_factory() as (http, _, _):
        assert (await http.get("/api/v1/code/scorer", headers=auth(READER))).status_code == 200
        response = await http.get("/api/v1/code/config", headers=auth(READER))
        assert response.status_code == 404 and response.json()["error"]["code"] == "MODULE_NOT_ALLOWED"


async def test_catalogues_expose_debaters_scenarios_and_corpus(app_factory):
    async with app_factory() as (http, _, _):
        debaters = (await http.get("/api/v1/debaters", headers=auth(READER))).json()
        assert [d["name"] for d in debaters] == ["proponent", "skeptic", "verifier"]
        scenarios = (await http.get("/api/v1/scenarios", headers=auth(READER))).json()
        assert len(scenarios) >= 8
        corpus = (await http.get("/api/v1/corpus", headers=auth(READER))).json()
        assert all({"id", "title", "text"} <= set(item) for item in corpus)


async def test_validation_errors_do_not_echo_the_submitted_values(app_factory):
    async with app_factory() as (http, tenant, _):
        response = await start(http, tenant, "unanimous-first-round", question="short")
        assert response.status_code == 422
        assert "short" not in response.text
        assert response.json()["error"]["code"] == "VALIDATION_FAILED"


async def test_a_partner_operator_cannot_act_inside_the_learning_tenant(app_factory):
    async with app_factory() as (http, tenant, _):
        response = await start(http, tenant, "unanimous-first-round", key=PARTNER)
        assert response.status_code == 403
