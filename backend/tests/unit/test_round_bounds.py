"""Round bounds and the no-consensus outcome, exercised through the real LangGraph wiring with the fixture debaters."""

import pytest

from tests.support import MemorySink, make_deps, make_state, run_graph


@pytest.mark.parametrize("max_rounds", [1, 2, 3, 5])
async def test_a_non_converging_debate_runs_exactly_max_rounds_and_no_more(max_rounds):
    sink = MemorySink()
    state = make_state(scenario="persistent-split", max_rounds=max_rounds, token_budget=20000)
    final = await run_graph(state, make_deps(sink))
    assert len(final["rounds"]) == max_rounds
    debater_events = [e for e in sink.all_events() if e["kind"] == "debater"]
    assert len(debater_events) == 3 * max_rounds
    assert final["usage"]["rounds"] == max_rounds


async def test_no_consensus_is_a_completed_verdict_with_no_winning_option():
    final = await run_graph(make_state(scenario="persistent-split", max_rounds=3), make_deps())
    assert final["terminal"]["reason"] == "no_consensus"
    assert final["terminal"]["verdict"] == "no_consensus"
    assert final["terminal"]["verdict_option"] is None
    assert final["terminal"]["error_code"] is None
    assert final["terminal"]["final_score"] == 0.0


async def test_no_consensus_keeps_unresolved_disagreements_for_the_final_round():
    final = await run_graph(make_state(scenario="persistent-split", max_rounds=2), make_deps())
    assert final["unresolved"], "a split debate must leave unresolved disagreements"
    assert {flag["kind"] for flag in final["unresolved"]} == {"split"}
    assert {flag["debater"] for flag in final["unresolved"]} == {"proponent", "skeptic", "verifier"}


async def test_the_round_limit_is_recorded_as_a_guard_event():
    sink = MemorySink()
    await run_graph(make_state(scenario="persistent-split", max_rounds=2), make_deps(sink))
    guards = [e for e in sink.all_events() if e["kind"] == "guard" and e["subject"] == "ROUND_LIMIT"]
    assert len(guards) == 1
    assert guards[0]["outcome"] == "denied"


async def test_consensus_stops_the_debate_early_without_spending_later_rounds():
    sink = MemorySink()
    final = await run_graph(make_state(scenario="unanimous-first-round", max_rounds=5), make_deps(sink))
    assert len(final["rounds"]) == 1
    assert final["terminal"]["reason"] == "consensus_reached"
    assert final["terminal"]["verdict_option"] == "deny"
    assert final["terminal"]["final_score"] == 1.0


async def test_consensus_in_round_two_is_reached_and_round_two_is_the_last_round():
    final = await run_graph(make_state(scenario="converge-by-round-two", max_rounds=3), make_deps())
    assert len(final["rounds"]) == 2
    assert final["rounds"][1]["consensus"]["reached"] is True
    assert final["rounds"][1]["consensus"]["revisions"] == ["skeptic"]
    assert final["terminal"]["verdict_option"] == "approve"


async def test_a_tied_first_round_is_not_a_consensus_when_the_round_limit_is_one():
    final = await run_graph(make_state(scenario="converge-by-round-two", max_rounds=1), make_deps())
    assert len(final["rounds"]) == 1
    assert final["rounds"][0]["consensus"]["tie"] is True
    assert final["terminal"]["reason"] == "no_consensus"
