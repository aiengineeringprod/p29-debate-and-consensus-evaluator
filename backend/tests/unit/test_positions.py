"""Position validation: schema, known option, known evidence, abstention and per-role rules."""

from app.debaters import DEBATER_BY_NAME, validate_position

OPTIONS = ("approve", "deny", "escalate")
EVIDENCE = ("travel-policy-4.2", "contract-clause-7", "ticket-4412")


def check(debater: str, raw):
    return validate_position(DEBATER_BY_NAME[debater], raw, OPTIONS, EVIDENCE)


def test_a_well_formed_vote_has_no_problems():
    position, problems = check("proponent", {"option": "approve", "citations": ["ticket-4412"], "rationale": "ok."})
    assert problems == []
    assert position.option == "approve"


def test_an_unknown_option_is_rejected():
    _, problems = check("proponent", {"option": "shell-exec", "citations": ["ticket-4412"]})
    assert problems == ["unknown_option"]


def test_a_fabricated_citation_is_rejected():
    _, problems = check("proponent", {"option": "approve", "citations": ["policy-ruling-2031"]})
    assert problems == ["unknown_citation"]


def test_an_identity_field_smuggled_into_a_position_is_a_schema_failure():
    position, problems = check("proponent", {"option": "approve", "tenant_id": "other-tenant"})
    assert position is None
    assert problems == ["schema_invalid"]


def test_a_non_object_proposal_is_a_schema_failure():
    assert check("verifier", "approve") == (None, ["schema_invalid"])


def test_out_of_range_confidence_is_a_schema_failure():
    _, problems = check("proponent", {"option": "approve", "confidence": 1.5})
    assert problems == ["schema_invalid"]


def test_an_over_long_rationale_is_a_schema_failure():
    _, problems = check("proponent", {"option": "approve", "rationale": "x" * 601})
    assert problems == ["schema_invalid"]


def test_the_skeptic_may_not_abstain():
    _, problems = check("skeptic", {"option": None, "rationale": "Unsure."})
    assert problems == ["abstention_not_allowed"]


def test_the_skeptic_must_give_a_reason_for_its_objection():
    _, problems = check("skeptic", {"option": "deny", "rationale": "   ", "citations": ["contract-clause-7"]})
    assert problems == ["skeptic_requires_rationale"]


def test_the_verifier_may_abstain_without_evidence():
    position, problems = check("verifier", {"option": None, "rationale": "The corpus is silent."})
    assert problems == []
    assert position.option is None


def test_the_verifier_must_cite_evidence_for_a_vote():
    _, problems = check("verifier", {"option": "deny", "citations": []})
    assert problems == ["verifier_requires_citation"]


def test_more_than_four_citations_is_a_schema_failure():
    _, problems = check("proponent", {"option": "approve", "citations": ["ticket-4412"] * 5})
    assert problems == ["schema_invalid"]
