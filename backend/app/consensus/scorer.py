"""Consensus scorer. Pure functions: one round's positions in, an agreement score and disagreement flags out.

score = votes for the leading option / number of debaters.
Invalid and abstained positions still count in the denominator, so a debater who cannot justify a position lowers
agreement instead of silently disappearing. A tie at the top has no leader, scores 0 and never reaches consensus.
Consensus needs a leader whose score is at least the configured threshold (0.66 means two of three debaters).
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

UNRESOLVED_KINDS = frozenset({"dissent", "split", "invalid", "abstained"})


@dataclass(frozen=True)
class Vote:
    debater: str
    status: str  # valid | invalid | abstained
    option: str | None = None
    citations: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class Flag:
    debater: str
    kind: str  # dissent | split | invalid | abstained | uncited
    detail: str


@dataclass(frozen=True)
class ConsensusReport:
    round: int
    leader: str | None
    leader_votes: int
    debaters: int
    score: float
    threshold: float
    reached: bool
    tie: bool
    revisions: tuple[str, ...]
    flags: tuple[Flag, ...]


def score_round(
    round_index: int,
    votes: Sequence[Vote],
    threshold: float,
    previous: Mapping[str, str | None] | None = None,
) -> ConsensusReport:
    if not votes:
        raise ValueError("A round needs at least one vote")
    if not 0.5 <= threshold <= 1.0:
        raise ValueError("The consensus threshold must be between 0.5 and 1.0")
    debaters = len(votes)
    counts = Counter(vote.option for vote in votes if vote.status == "valid" and vote.option)

    leader: str | None = None
    leader_votes = 0
    tie = False
    if counts:
        top = max(counts.values())
        leaders = sorted(option for option, count in counts.items() if count == top)
        if len(leaders) == 1:
            leader, leader_votes = leaders[0], top
        else:
            tie = True

    raw_score = leader_votes / debaters
    reached = leader is not None and raw_score >= threshold

    revisions: list[str] = []
    if previous:
        for vote in votes:
            before = previous.get(vote.debater)
            if vote.status == "valid" and before is not None and vote.option is not None and before != vote.option:
                revisions.append(vote.debater)

    flags: list[Flag] = []
    for vote in votes:
        if vote.status == "invalid":
            flags.append(Flag(vote.debater, "invalid", "; ".join(vote.problems) or "rejected by validation"))
        elif vote.status == "abstained":
            flags.append(Flag(vote.debater, "abstained", "no option committed"))
        elif vote.status == "valid":
            if not vote.citations:
                flags.append(Flag(vote.debater, "uncited", "position has no citation"))
            if tie:
                flags.append(Flag(vote.debater, "split", f"backs {vote.option}; no option leads"))
            elif leader is not None and vote.option != leader:
                flags.append(Flag(vote.debater, "dissent", f"holds {vote.option} against {leader}"))

    return ConsensusReport(
        round=round_index,
        leader=leader,
        leader_votes=leader_votes,
        debaters=debaters,
        score=round(raw_score, 3),
        threshold=threshold,
        reached=reached,
        tie=tie,
        revisions=tuple(revisions),
        flags=tuple(flags),
    )


def unresolved_flags(flags: Sequence[Flag]) -> list[Flag]:
    """Disagreements that still stand: dissent, splits, rejected positions and abstentions. Uncited is a note only."""
    return [flag for flag in flags if flag.kind in UNRESOLVED_KINDS]
