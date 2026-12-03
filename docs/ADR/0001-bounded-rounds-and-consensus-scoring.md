# ADR 0001: Bounded rounds and a deterministic consensus scorer

**Status:** accepted for this learning build.

## Context
A debate between model debaters can run without end, and its verdict can be swayed by whichever argument reads most
confidently. The PRD asks for bounded behaviour, measurable agreement and evidence of unresolved disagreement.

## Decision
- The round count is capped (`max_rounds`, 1 to 5). Reaching the cap without consensus is a completed verdict,
  `no_consensus`. It is not an error.
- Agreement is computed by a pure function over validated positions: `leader votes / debaters`. Invalid and
  abstained positions count in the denominator. A tie has no leader and scores zero.
- Consensus requires the leader's score to reach the threshold (default 0.66).
- Verdicts are never taken from model text. Debater output can only become a validated position.

## Consequences
- Easy to test: the scorer and the round bound are deterministic and covered by unit tests.
- A debater that keeps failing validation lowers agreement, so the system cannot be pushed into consensus by
  rejected proposals.
- Scores are coarse (with three debaters the values are 0, 0.33, 0.67 or 1). That is intentional for a learning build.
- Semantic quality of the arguments is not measured here. It would need an evaluation set, which is deferred.

## Alternatives considered
- Let a judge model decide the verdict: rejected, because it moves the policy into the model.
- Open-ended debate until agreement: rejected, because it is unbounded and costly.
- Majority vote with no rounds: kept as the comparison baseline in the PRD, not implemented here.
