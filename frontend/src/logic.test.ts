import { describe, expect, test } from "vitest";
import {
  budgetMeters, debaterPosition, describeDebate, eventsOfKind, formatFlag, formatMs, formatReason, formatScore,
  inRange, meterRatio, meterTone, positionLabel, scorePercent, scoreSummary, scoreTone, shortId, validatePurpose,
  validateQuestion, verdictHeadline, visibleRounds,
} from "./logic";
import type { Consensus, Debate, DebateEvent, Round } from "./types";

const debate = (overrides: Partial<Debate> = {}): Debate => ({
  id: "1b4e28ba-2fa1-11d2-883f-0016d3cca427", tenant_id: "learning-lab", caller_id: "c", purpose: "purpose here",
  scenario: "converge-by-round-two", question_preview: "Should the flight be approved?", options: ["approve", "deny", "escalate"],
  status: "completed", termination_reason: "consensus_reached", error_code: null, error_message: null,
  verdict: "consensus_reached", verdict_option: "approve", final_score: 0.667, rounds: [], unresolved: [],
  citations: ["ticket-4412"],
  limits: { max_rounds: 3, consensus_threshold: 0.66, token_budget: 6000, deadline_seconds: 10, max_retries: 2 },
  usage: { rounds: 2, debater_calls: 6, retries: 0, tokens_in: 900, tokens_out: 120, invalid_positions: 0,
    injection_flags: 0, elapsed_ms: 1500 },
  estimated_cost_usd: 0.002, idempotency_key: null, correlation_id: "corr", trace_id: "a".repeat(32),
  cancel_requested: false, created_at: "2026-12-03T10:00:00Z", started_at: null, finished_at: null,
  policy_version: "consensus-policy-2026.12-v1", ...overrides,
});

const consensus = (overrides: Partial<Consensus> = {}): Consensus => ({
  round: 1, leader: "approve", leader_votes: 2, debaters: 3, score: 0.667, threshold: 0.66, reached: true,
  tie: false, revisions: [], flags: [], ...overrides,
});

const event = (overrides: Partial<DebateEvent>): DebateEvent => ({
  seq: 1, span_id: "s", kind: "round", actor: "moderator", subject: "round 1", outcome: "recorded",
  summary: "x", detail: {}, offset_ms: 0, duration_ms: 0, created_at: "2026-12-03T10:00:00Z", ...overrides,
});

describe("reveal playback", () => {
  test("reveals one round per tick and never exceeds the total", () => {
    expect(visibleRounds(3, 0)).toBe(0);
    expect(visibleRounds(3, 1)).toBe(1);
    expect(visibleRounds(3, 3)).toBe(3);
    expect(visibleRounds(3, 9)).toBe(3);
    expect(visibleRounds(0, 2)).toBe(0);
  });
});

describe("consensus score presentation", () => {
  test("a reached leader is reached, a tie is split, a lone open score is open", () => {
    expect(scoreTone(consensus())).toBe("reached");
    expect(scoreTone(consensus({ reached: false, tie: true, leader: null, score: 0 }))).toBe("split");
    expect(scoreTone(consensus({ reached: false, leader: "deny", score: 0.333 }))).toBe("open");
    expect(scoreTone(null)).toBe("idle");
  });

  test("score percent is clamped and rounded", () => {
    expect(scorePercent(0.667)).toBe(67);
    expect(scorePercent(1.4)).toBe(100);
    expect(scorePercent(-0.2)).toBe(0);
  });

  test("the summary names the leader or explains why there is none", () => {
    expect(scoreSummary(consensus())).toBe("approve leads with 2 of 3");
    expect(scoreSummary(consensus({ leader: null, tie: true }))).toContain("tie");
    expect(scoreSummary(null)).toBe("Not scored yet");
  });

  test("formatScore shows two decimals and a dash when there is no score", () => {
    expect(formatScore(0.667)).toBe("0.67");
    expect(formatScore(null)).toBe("-");
  });
});

describe("verdict headline", () => {
  test("consensus names the option and the round count", () => {
    const headline = verdictHeadline(debate({ rounds: [{ round: 1, positions: [], consensus: null }, { round: 2, positions: [], consensus: null }] }));
    expect(headline.tone).toBe("ok");
    expect(headline.title).toBe("Consensus: approve");
    expect(headline.detail).toContain("2 rounds");
  });

  test("no consensus reports the unresolved count and never names an option", () => {
    const headline = verdictHeadline(debate({
      status: "completed", termination_reason: "no_consensus", verdict: "no_consensus", verdict_option: null,
      unresolved: [{ debater: "skeptic", kind: "dissent", detail: "holds deny against approve" }],
    }));
    expect(headline.tone).toBe("warn");
    expect(headline.title).toBe("No consensus");
    expect(headline.detail).toContain("1 disagreement unresolved");
  });

  test("an unknown outcome is a failure with its error code", () => {
    const headline = verdictHeadline(debate({
      status: "failed", termination_reason: "unknown_outcome", verdict: null, verdict_option: null,
      error_code: "UNKNOWN_REMOTE_OUTCOME",
    }));
    expect(headline.tone).toBe("danger");
    expect(headline.title).toBe("Unknown remote outcome");
    expect(headline.detail).toContain("UNKNOWN_REMOTE_OUTCOME");
  });

  test("a running debate says which round it is on", () => {
    const headline = verdictHeadline(debate({ status: "running", verdict: null, termination_reason: null, usage: { ...debate().usage, rounds: 2 } }));
    expect(headline.title).toBe("Debating");
    expect(headline.detail).toContain("Round 2 of 3");
  });

  test("describeDebate gives the verdict sentence for finished debates", () => {
    expect(describeDebate(debate())).toContain("Consensus: approve");
    expect(describeDebate(debate({ status: "queued" }))).toContain("Queued");
  });
});

describe("budgets", () => {
  test("ratio is clamped and zero when the limit is zero", () => {
    expect(meterRatio(2, 4)).toBe(0.5);
    expect(meterRatio(9, 4)).toBe(1);
    expect(meterRatio(1, 0)).toBe(0);
  });

  test("tone warns at three quarters and is danger when spent", () => {
    expect(meterTone(0.5, true)).toBe("ok");
    expect(meterTone(0.75, true)).toBe("warn");
    expect(meterTone(1, true)).toBe("danger");
    expect(meterTone(0.1, false)).toBe("idle");
  });

  test("tokens combine input and output, and the deadline is in milliseconds", () => {
    const meters = budgetMeters(debate(), true);
    expect(meters.find((meter) => meter.key === "tokens")?.used).toBe(1020);
    expect(meters.find((meter) => meter.key === "deadline")?.limit).toBe(10000);
    expect(meters.find((meter) => meter.key === "rounds")?.limit).toBe(3);
  });

  test("retries are bounded by the per-debater retry limit across three debaters", () => {
    const meters = budgetMeters(debate({ usage: { ...debate().usage, retries: 6 } }), false);
    expect(meters.find((meter) => meter.key === "retries")).toMatchObject({ used: 6, limit: 6, tone: "danger" });
  });
});

describe("positions and flags", () => {
  const round: Round = {
    round: 1,
    positions: [
      { debater: "proponent", round: 1, status: "valid", option: "approve", confidence: 0.6, rationale: "a", citations: ["ticket-4412"], problems: [], trust: "untrusted" },
      { debater: "verifier", round: 1, status: "invalid", option: "approve", confidence: null, rationale: "", citations: ["policy-ruling-2031"], problems: ["unknown_citation"], trust: "untrusted" },
    ],
    consensus: null,
  };

  test("finds a debater's position in a round, or null when absent", () => {
    expect(debaterPosition(round, "proponent")?.option).toBe("approve");
    expect(debaterPosition(round, "skeptic")).toBeNull();
    expect(debaterPosition(undefined, "proponent")).toBeNull();
  });

  test("labels rejected and abstaining positions honestly", () => {
    expect(positionLabel({ status: "invalid", option: "approve" })).toBe("rejected");
    expect(positionLabel({ status: "abstained", option: null })).toBe("abstains");
    expect(positionLabel({ status: "valid", option: "deny" })).toBe("deny");
  });

  test("flag kinds have readable labels", () => {
    expect(formatFlag("dissent")).toBe("Dissent");
    expect(formatFlag("invalid")).toBe("Rejected");
    expect(formatFlag("other")).toBe("other");
  });

  test("the event trail can be filtered by kind", () => {
    const events = [event({ kind: "round" }), event({ seq: 2, kind: "debater" }), event({ seq: 3, kind: "consensus" })];
    expect(eventsOfKind(events, "consensus").map((item) => item.seq)).toEqual([3]);
  });
});

describe("validation mirrors the API contract", () => {
  test("question length is 10 to 500 characters", () => {
    expect(validateQuestion("x".repeat(9))).not.toBeNull();
    expect(validateQuestion("x".repeat(10))).toBeNull();
    expect(validateQuestion("x".repeat(500))).toBeNull();
    expect(validateQuestion("x".repeat(501))).not.toBeNull();
  });

  test("purpose length is 5 to 200 characters", () => {
    expect(validatePurpose("abcd")).not.toBeNull();
    expect(validatePurpose("abcde")).toBeNull();
  });

  test("round and threshold ranges are inclusive at both edges", () => {
    expect(inRange(1, 1, 5)).toBe(true);
    expect(inRange(5, 1, 5)).toBe(true);
    expect(inRange(6, 1, 5)).toBe(false);
    expect(inRange(Number.NaN, 1, 5)).toBe(false);
  });

  test("short ids are eight characters and durations format by size", () => {
    expect(shortId("1b4e28ba-2fa1")).toBe("1b4e28ba");
    expect(formatMs(420)).toBe("420 ms");
    expect(formatMs(2500)).toBe("2.50 s");
    expect(formatMs(12000)).toBe("12.0 s");
    expect(formatReason(null)).toBe("In progress");
    expect(formatReason("no_consensus")).toBe("No consensus");
  });
});
