import asyncio
import time

import pytest

from app.comparison import CaseEvents, evaluate
from app.contracts import ComparisonCreate
from app.debate.deps import DebateDeps
from app.providers.fixture import FixtureDebater


def request(**overrides):
    return ComparisonCreate(tenant_id="test-tenant", caller_id="operator", purpose="Compare strategies", **overrides)


@pytest.mark.asyncio
async def test_three_strategies_share_dataset_seed_and_have_measured_reference_scores():
    deps = DebateDeps(CaseEvents(), FixtureDebater())
    first = await evaluate(deps, request(), 0.002)
    second = await evaluate(deps, request(), 0.002)
    assert [card.strategy for card in first.scorecards] == ["single_agent", "debate", "independent_vote"]
    assert [card.correctness for card in first.scorecards] == [0.5, 0.75, 0.25]
    assert first.dataset_sha256 == second.dataset_sha256
    assert first.question_order == second.question_order
    for card, replay in zip(first.scorecards, second.scorecards, strict=True):
        assert [case.question_id for case in card.cases] == first.question_order
        assert [case.option for case in card.cases] == [case.option for case in replay.cases]
        assert card.reported_tokens == replay.reported_tokens
        assert card.reported_tokens == sum(case.usage.tokens_in + case.usage.tokens_out for case in card.cases)
        assert card.reported_tokens <= 20000
        assert card.questions == 4 and card.usage_complete


@pytest.mark.asyncio
async def test_single_and_independent_votes_never_receive_peer_positions():
    class InspectingDebater(FixtureDebater):
        async def propose(self, scenario, call):
            if call.round == 1:
                assert "Peer positions from the previous round" not in call.user_message
            else:
                assert "Peer positions from the previous round" in call.user_message
            return await super().propose(scenario, call)

    report = await evaluate(DebateDeps(CaseEvents(), InspectingDebater()), request(), 0.002)
    single, debate, vote = report.scorecards
    assert all(case.usage.debater_calls == 1 and len(case.rounds) == 1 for case in single.cases)
    assert all(case.usage.debater_calls == 3 and len(case.rounds) == 1 for case in vote.cases)
    assert any(len(case.rounds) > 1 for case in debate.cases)
    assert single.disagreement_rate == 0
    assert vote.disagreement_rate > 0


@pytest.mark.asyncio
async def test_small_strategy_budget_stops_before_provider_calls_and_does_not_invent_answers():
    report = await evaluate(DebateDeps(CaseEvents(), FixtureDebater()), request(token_budget=500), 0.002)
    for card in report.scorecards:
        assert card.reported_tokens == 0 and card.failed_questions == 4
        assert card.correctness == 0 and card.disagreement_rate is None
        assert all(case.option is None and case.usage.debater_calls == 0 for case in card.cases)
        assert all(case.termination_reason == "budget_exhausted" for case in card.cases)


@pytest.mark.asyncio
async def test_deadline_is_shared_across_questions_and_timeout_usage_is_not_claimed_complete():
    class SlowDebater(FixtureDebater):
        calls = 0

        async def propose(self, scenario, call):
            self.calls += 1
            await asyncio.sleep(10)
            return await super().propose(scenario, call)

    provider = SlowDebater()
    began = time.monotonic()
    report = await evaluate(
        DebateDeps(CaseEvents(), provider),
        request(deadline_seconds=1, max_retries=0),
        0.002,
    )
    assert time.monotonic() - began < 5
    assert provider.calls == 3, "Each strategy gets one deadline, not a new deadline for every question"
    for card in report.scorecards:
        assert card.failed_questions == 4 and card.correctness == 0
        assert not card.usage_complete
        assert all(case.option is None and not case.usage_complete for case in card.cases)
