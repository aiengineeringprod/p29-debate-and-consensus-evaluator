import type { Consensus, Debate, DebateEvent, EventKind, Reason, Round } from "./types";

export type Tone = "ok" | "warn" | "danger" | "idle";
export type Meter = { key: string; label: string; used: number; limit: number; unit: string; ratio: number; tone: Tone };
export type ScoreTone = "reached" | "split" | "open" | "idle";

export const DEBATERS = ["proponent", "skeptic", "verifier"] as const;

const REASON_LABELS: Record<Reason, string> = {
  consensus_reached: "Consensus reached",
  no_consensus: "No consensus",
  budget_exhausted: "Budget exhausted",
  timed_out: "Deadline exceeded",
  cancelled: "Cancelled",
  dependency_failed: "Dependency failed",
  unknown_outcome: "Unknown remote outcome",
  internal_failure: "Internal failure",
};

export const KIND_LABELS: Record<EventKind, string> = {
  round: "Round",
  debater: "Debater",
  consensus: "Score",
  guard: "Guard",
  verdict: "Verdict",
};

const FLAG_LABELS: Record<string, string> = {
  dissent: "Dissent",
  split: "Split",
  invalid: "Rejected",
  abstained: "Abstained",
  uncited: "Uncited",
};

export function formatStatus(status: string): string {
  return status.replace(/_/g, " ");
}

export function formatReason(reason: string | null): string {
  if (!reason) return "In progress";
  return REASON_LABELS[reason as Reason] ?? reason.replace(/_/g, " ");
}

export function formatFlag(kind: string): string {
  return FLAG_LABELS[kind] ?? kind;
}

export function formatMs(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(ms < 10000 ? 2 : 1)} s`;
}

export function formatScore(score: number | null): string {
  return score === null ? "-" : score.toFixed(2);
}

export function shortId(id: string): string {
  return id.slice(0, 8);
}

export function inRange(value: number, min: number, max: number): boolean {
  return Number.isFinite(value) && value >= min && value <= max;
}

export function validateQuestion(question: string): string | null {
  if (question.length < 10) return "Enter a question of at least 10 characters.";
  if (question.length > 500) return "Questions are limited to 500 characters.";
  return null;
}

export function validatePurpose(purpose: string): string | null {
  if (purpose.trim().length < 5) return "Give a purpose of at least 5 characters.";
  if (purpose.length > 200) return "Purposes are limited to 200 characters.";
  return null;
}

/** How many rounds the animated debate has revealed. The tick counts reveal steps from zero. */
export function visibleRounds(total: number, tick: number): number {
  return Math.max(0, Math.min(total, tick));
}

export function meterRatio(used: number, limit: number): number {
  if (limit <= 0) return 0;
  return Math.min(1, Math.max(0, used / limit));
}

export function meterTone(ratio: number, active: boolean): Tone {
  if (ratio >= 1) return "danger";
  if (ratio >= 0.75) return "warn";
  return active ? "ok" : "idle";
}

/** Budget meters for one debate. A meter at 100 percent means that budget is spent. */
export function budgetMeters(debate: Debate, active: boolean): Meter[] {
  const { limits, usage } = debate;
  const rows: Omit<Meter, "ratio" | "tone">[] = [
    { key: "rounds", label: "Rounds", used: usage.rounds, limit: limits.max_rounds, unit: "rounds" },
    { key: "tokens", label: "Tokens", used: usage.tokens_in + usage.tokens_out, limit: limits.token_budget, unit: "tokens" },
    { key: "retries", label: "Retries", used: usage.retries, limit: limits.max_retries * DEBATERS.length, unit: "retries" },
    { key: "deadline", label: "Deadline", used: usage.elapsed_ms, limit: limits.deadline_seconds * 1000, unit: "ms" },
  ];
  return rows.map((row) => {
    const ratio = meterRatio(row.used, row.limit);
    return { ...row, ratio, tone: meterTone(ratio, active) };
  });
}

export function scoreTone(consensus: Consensus | null): ScoreTone {
  if (!consensus) return "idle";
  if (consensus.reached) return "reached";
  if (consensus.tie) return "split";
  return "open";
}

/** Score bar width in percent, clamped to the 0..100 range. */
export function scorePercent(score: number): number {
  return Math.round(Math.min(1, Math.max(0, score)) * 100);
}

export function debaterPosition(round: Round | undefined, debater: string) {
  return round?.positions.find((position) => position.debater === debater) ?? null;
}

export function positionLabel(position: { status: string; option: string | null }): string {
  if (position.status === "invalid") return "rejected";
  if (position.status === "abstained" || position.option === null) return "abstains";
  return position.option;
}

export type Headline = { tone: "ok" | "warn" | "danger" | "idle"; title: string; detail: string };

/** The final verdict as one line for the banner. Active debates say what is still happening. */
export function verdictHeadline(debate: Debate): Headline {
  if (debate.status === "queued") return { tone: "idle", title: "Queued", detail: "The debate starts in the background." };
  if (debate.status === "running") {
    const rounds = debate.usage.rounds;
    return { tone: "idle", title: "Debating", detail: `Round ${Math.max(rounds, 1)} of ${debate.limits.max_rounds} in progress.` };
  }
  if (debate.verdict === "consensus_reached") {
    const count = debate.rounds.length;
    return {
      tone: "ok",
      title: `Consensus: ${debate.verdict_option ?? "-"}`,
      detail: `Reached in ${count} ${count === 1 ? "round" : "rounds"} with score ${formatScore(debate.final_score)}.`,
    };
  }
  if (debate.verdict === "no_consensus") {
    const open = debate.unresolved.length;
    return {
      tone: "warn",
      title: "No consensus",
      detail: `The round limit of ${debate.limits.max_rounds} ended the debate. ${open} disagreement${open === 1 ? "" : "s"} unresolved.`,
    };
  }
  return {
    tone: "danger",
    title: formatReason(debate.termination_reason),
    detail: debate.error_code ? `No verdict. Recorded as ${debate.error_code}.` : "No verdict was reached.",
  };
}

export function describeDebate(debate: Debate): string {
  if (debate.status === "queued") return "Queued. The debate starts in the background.";
  if (debate.status === "running") return "Debating. Each position and score appears as it is recorded.";
  const code = debate.error_code ? ` (${debate.error_code})` : "";
  if (debate.verdict) return `${verdictHeadline(debate).title}. ${verdictHeadline(debate).detail}`;
  return `${formatReason(debate.termination_reason)}${code}. The debate stopped at a recorded boundary.`;
}

export function unresolvedCount(debate: Pick<Debate, "unresolved">): number {
  return debate.unresolved.length;
}

export function eventsOfKind(events: DebateEvent[], kind: EventKind): DebateEvent[] {
  return events.filter((event) => event.kind === kind);
}

/** Groups the event trail by round number so the timeline can show each round's own scoring events. */
export function scoreSummary(consensus: Consensus | null): string {
  if (!consensus) return "Not scored yet";
  if (consensus.leader === null) return `No leading option (${consensus.tie ? "tie" : "no valid votes"})`;
  return `${consensus.leader} leads with ${consensus.leader_votes} of ${consensus.debaters}`;
}
