"""Consensus scoring: agreement, threshold, ties, abstentions, revisions and flags. Pure functions, no I/O."""

import pytest

from app.consensus.scorer import Vote, score_round, unresolved_flags


def vote(debater: str, option: str | None, *, status: str = "valid", citations=("ticket-4412",), problems=()):
    if status != "valid":
        return Vote(debater=debater, status=status, option=None, citations=tuple(citations), problems=tuple(problems))
    return Vote(debater=debater, status="valid", option=option, citations=tuple(citations))


def test_unanimous_round_scores_one_and_reaches_consensus():
    report = score_round(1, [vote("a", "deny"), vote("b", "deny"), vote("c", "deny")], threshold=0.66)
    assert report.leader == "deny"
    assert report.leader_votes == 3
    assert report.score == 1.0
    assert report.reached is True
    assert report.tie is False
    assert report.flags == ()


def test_two_of_three_meets_the_default_threshold_of_0_66():
    report = score_round(1, [vote("a", "approve"), vote("b", "approve"), vote("c", "deny")], threshold=0.66)
    assert report.score == pytest.approx(0.667)
    assert report.reached is True


def test_two_of_three_fails_a_stricter_threshold_of_0_7():
    report = score_round(1, [vote("a", "approve"), vote("b", "approve"), vote("c", "deny")], threshold=0.7)
    assert report.leader == "approve"
    assert report.reached is False


def test_a_three_way_tie_has_no_leader_scores_zero_and_never_reaches_consensus():
    report = score_round(1, [vote("a", "approve"), vote("b", "deny"), vote("c", "escalate")], threshold=0.5)
    assert report.tie is True
    assert report.leader is None
    assert report.score == 0.0
    assert report.reached is False
    assert {flag.kind for flag in report.flags} == {"split"}


def test_all_invalid_round_scores_zero():
    votes = [vote(name, None, status="invalid", problems=("unknown_option",)) for name in ("a", "b", "c")]
    report = score_round(2, votes, threshold=0.66)
    assert report.score == 0.0
    assert report.leader is None
    assert report.reached is False
    assert all(flag.kind == "invalid" for flag in report.flags)


def test_invalid_and_abstained_positions_stay_in_the_denominator():
    votes = [vote("a", "deny"), vote("b", "deny"), vote("c", None, status="abstained")]
    report = score_round(1, votes, threshold=0.66)
    assert report.debaters == 3
    assert report.score == pytest.approx(0.667)
    assert any(flag.kind == "abstained" and flag.debater == "c" for flag in report.flags)


def test_an_invalid_debater_lowers_agreement_instead_of_disappearing():
    votes = [vote("a", "deny"), vote("b", "deny"), vote("c", None, status="invalid", problems=("unknown_citation",))]
    report = score_round(1, votes, threshold=1.0)
    assert report.score == pytest.approx(0.667)
    assert report.reached is False


def test_dissent_is_flagged_against_the_leader():
    report = score_round(1, [vote("a", "approve"), vote("b", "approve"), vote("c", "deny")], threshold=0.66)
    dissent = [flag for flag in report.flags if flag.kind == "dissent"]
    assert [flag.debater for flag in dissent] == ["c"]
    assert "against approve" in dissent[0].detail


def test_uncited_valid_position_is_a_note_not_an_unresolved_disagreement():
    report = score_round(1, [vote("a", "deny", citations=()), vote("b", "deny"), vote("c", "deny")], threshold=0.66)
    kinds = [flag.kind for flag in report.flags]
    assert kinds == ["uncited"]
    assert unresolved_flags(report.flags) == []


def test_revisions_are_detected_against_the_previous_round():
    previous = {"a": "approve", "b": "deny", "c": "escalate"}
    votes = [vote("a", "approve"), vote("b", "approve"), vote("c", "escalate")]
    report = score_round(2, votes, threshold=0.66, previous=previous)
    assert report.revisions == ("b",)


def test_an_abstention_in_the_previous_round_is_not_a_revision():
    report = score_round(2, [vote("a", "deny")], threshold=0.5, previous={"a": None})
    assert report.revisions == ()


def test_unresolved_flags_keep_dissent_split_invalid_and_abstained_only():
    votes = [
        vote("a", "approve"),
        vote("b", "deny"),
        vote("c", None, status="invalid", problems=("unknown_option",)),
    ]
    report = score_round(3, votes, threshold=0.66)
    unresolved = {flag.kind for flag in unresolved_flags(report.flags)}
    assert unresolved == {"split", "invalid"}


@pytest.mark.parametrize("threshold", [0.49, 1.01])
def test_threshold_outside_the_range_is_rejected(threshold):
    with pytest.raises(ValueError):
        score_round(1, [vote("a", "deny")], threshold=threshold)


def test_an_empty_round_is_rejected():
    with pytest.raises(ValueError):
        score_round(1, [], threshold=0.66)
