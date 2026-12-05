import asyncio
from uuid import uuid4

import pytest

from tests.conftest import OPERATOR, PARTNER, READER, auth, running_app


def body(tenant, **overrides):
    return {"tenant_id": tenant, "caller_id": "operator", "purpose": "Compare strategies", **overrides}


async def submit(http, tenant, key="comparison-key", **overrides):
    return await http.post(
        "/api/v1/comparisons", headers={**auth(OPERATOR), "Idempotency-Key": key}, json=body(tenant, **overrides)
    )


async def finished(http, comparison_id):
    for _ in range(200):
        response = await http.get(f"/api/v1/comparisons/{comparison_id}", headers=auth(OPERATOR))
        value = response.json()
        if value["status"] not in {"queued", "running"}:
            return value
        await asyncio.sleep(0.02)
    pytest.fail("Comparison did not finish within four seconds")


@pytest.mark.asyncio
async def test_comparison_api_returns_three_matched_scorecards_and_queryable_events(keys_for_tenant):
    async with running_app(keys_for_tenant) as (http, tenant, _):
        created = await submit(http, tenant)
        assert created.status_code == 202
        value = await finished(http, created.json()["id"])
        assert value["status"] == "completed", value
        report = value["report"]
        assert [card["strategy"] for card in report["scorecards"]] == ["single_agent", "debate", "independent_vote"]
        assert [card["correctness"] for card in report["scorecards"]] == [0.5, 0.75, 0.25]
        for card in report["scorecards"]:
            assert [case["question_id"] for case in card["cases"]] == report["question_order"]
            assert card["reported_tokens"] <= report["settings"]["token_budget"]
            assert all(case["events"] for case in card["cases"])
        dataset = await http.get("/api/v1/comparison-dataset", headers=auth(READER))
        assert dataset.status_code == 200 and dataset.json()["version"] == report["dataset_version"]


@pytest.mark.asyncio
async def test_concurrent_comparison_replay_has_one_id_and_changed_body_conflicts(keys_for_tenant):
    async with running_app(keys_for_tenant) as (http, tenant, _):
        responses = await asyncio.gather(*(submit(http, tenant) for _ in range(4)))
        assert sorted(response.status_code for response in responses) == [200, 200, 200, 202]
        assert len({response.json()["id"] for response in responses}) == 1
        conflict = await submit(http, tenant, seed=31)
        assert conflict.status_code == 409
        rows = (await http.get("/api/v1/comparisons", headers=auth(OPERATOR))).json()
        assert len(rows) == 1


@pytest.mark.asyncio
async def test_comparison_identity_role_and_foreign_lookup_are_enforced(keys_for_tenant):
    async with running_app(keys_for_tenant) as (http, tenant, _):
        created = (await submit(http, tenant)).json()
        mine = await http.get(f"/api/v1/comparisons/{created['id']}", headers=auth(READER))
        foreign = await http.get(f"/api/v1/comparisons/{created['id']}", headers=auth(PARTNER))
        absent = await http.get(f"/api/v1/comparisons/{uuid4()}", headers=auth(PARTNER))
        assert mine.status_code == 200
        assert foreign.status_code == absent.status_code == 404
        assert foreign.json()["error"] == absent.json()["error"]
        assert (await http.get("/api/v1/comparisons", headers=auth(PARTNER))).json() == []
        denied = await http.post(
            "/api/v1/comparisons",
            headers={**auth(READER), "Idempotency-Key": "reader-attempt"},
            json=body(tenant, caller_id="viewer"),
        )
        assert denied.status_code == 403
        spoofed = await submit(http, "foreign-tenant")
        assert spoofed.status_code == 403
        missing = await http.post("/api/v1/comparisons", headers=auth(OPERATOR), json=body(tenant))
        assert missing.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid", [{"seed": -1}, {"seed": True}, {"max_rounds": 6}, {"deadline_seconds": 31}, {"role": "steward"}]
)
async def test_invalid_comparison_controls_are_rejected_before_execution(keys_for_tenant, invalid):
    async with running_app(keys_for_tenant) as (http, tenant, _):
        response = await submit(http, tenant, **invalid)
        assert response.status_code == 422
        assert (await http.get("/api/v1/comparisons", headers=auth(OPERATOR))).json() == []
