"""Contract boundaries for debate requests: positive, negative and boundary cases for every bounded field."""

import pytest
from pydantic import ValidationError

from app.contracts import DebateCreate, Position, Principal, role_at_least

BASE = {
    "tenant_id": "learning-lab",
    "caller_id": "local-operator",
    "purpose": "Decide a travel exception",
    "question": "Should the outage flight be approved?",
}


def create(**overrides):
    return DebateCreate.model_validate({**BASE, **overrides})


def test_defaults_are_a_three_round_debate_with_two_of_three_threshold():
    body = create()
    assert body.max_rounds == 3
    assert body.consensus_threshold == 0.66
    assert body.scenario == "unanimous-first-round"


@pytest.mark.parametrize("rounds", [1, 5])
def test_round_bounds_are_inclusive_at_one_and_five(rounds):
    assert create(max_rounds=rounds).max_rounds == rounds


@pytest.mark.parametrize("rounds", [0, 6, -1])
def test_rounds_outside_one_to_five_are_rejected(rounds):
    with pytest.raises(ValidationError):
        create(max_rounds=rounds)


@pytest.mark.parametrize("threshold", [0.5, 1.0])
def test_threshold_boundaries_are_accepted(threshold):
    assert create(consensus_threshold=threshold).consensus_threshold == threshold


@pytest.mark.parametrize("threshold", [0.49, 1.01])
def test_threshold_outside_the_range_is_rejected(threshold):
    with pytest.raises(ValidationError):
        create(consensus_threshold=threshold)


def test_question_shorter_than_ten_characters_is_rejected():
    with pytest.raises(ValidationError):
        create(question="too short")


def test_question_of_exactly_ten_characters_is_accepted():
    assert create(question="0123456789").question == "0123456789"


def test_unknown_fields_are_rejected_so_identity_cannot_be_smuggled_into_a_request():
    with pytest.raises(ValidationError):
        create(role="steward")


def test_token_budget_boundary_is_inclusive_at_500():
    assert create(token_budget=500).token_budget == 500
    with pytest.raises(ValidationError):
        create(token_budget=499)


def test_retries_are_capped_at_three():
    assert create(max_retries=3).max_retries == 3
    with pytest.raises(ValidationError):
        create(max_retries=4)


def test_a_scenario_name_must_match_the_catalogue_pattern():
    with pytest.raises(ValidationError):
        create(scenario="Bad Name!")


def test_a_position_rejects_identity_fields():
    with pytest.raises(ValidationError):
        Position.model_validate({"option": "deny", "caller_id": "someone"})


def test_a_position_confidence_must_be_between_zero_and_one():
    assert Position.model_validate({"option": "deny", "confidence": 1.0}).confidence == 1.0
    with pytest.raises(ValidationError):
        Position.model_validate({"option": "deny", "confidence": 1.01})


def test_roles_are_ordered_reader_operator_steward():
    assert role_at_least("steward", "operator")
    assert role_at_least("operator", "operator")
    assert not role_at_least("reader", "operator")


def test_principal_rejects_an_unknown_role():
    with pytest.raises(ValidationError):
        Principal.model_validate({"tenant_id": "t", "caller_id": "c", "role": "root"})
