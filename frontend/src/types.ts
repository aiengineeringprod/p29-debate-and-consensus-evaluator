export type Role = "reader" | "operator" | "steward";
export type DebateStatus = "queued" | "running" | "completed" | "failed";
export type Reason =
  | "consensus_reached" | "no_consensus" | "budget_exhausted" | "timed_out" | "cancelled"
  | "dependency_failed" | "unknown_outcome" | "internal_failure";
export type Verdict = "consensus_reached" | "no_consensus";
export type EventKind = "round" | "debater" | "consensus" | "guard" | "verdict";
export type EventOutcome =
  | "ok" | "invalid" | "retried" | "timeout" | "unknown" | "reached" | "not_reached" | "denied" | "recorded"
  | "cancelled" | "error";
export type PositionStatus = "valid" | "invalid" | "abstained";
export type DebaterName = "proponent" | "skeptic" | "verifier";

export type Session = {
  tenant_id: string; caller_id: string; role: Role; provider: string;
  fault_injection: boolean; policy_version: string; api_version: string;
};
export type Limits = {
  max_rounds: number; consensus_threshold: number; token_budget: number; deadline_seconds: number; max_retries: number;
};
export type Usage = {
  rounds: number; debater_calls: number; retries: number; tokens_in: number; tokens_out: number;
  invalid_positions: number; injection_flags: number; elapsed_ms: number;
};
export type Position = {
  debater: string; round: number; status: PositionStatus; option: string | null; confidence: number | null;
  rationale: string; citations: string[]; problems: string[]; trust: "untrusted";
};
export type FlagKind = "dissent" | "split" | "invalid" | "abstained" | "uncited";
export type Flag = { debater: string; kind: FlagKind; detail: string };
export type Consensus = {
  round: number; leader: string | null; leader_votes: number; debaters: number; score: number;
  threshold: number; reached: boolean; tie: boolean; revisions: string[]; flags: Flag[];
};
export type Round = { round: number; positions: Position[]; consensus: Consensus | null };
export type Debate = {
  id: string; tenant_id: string; caller_id: string; purpose: string; scenario: string; question_preview: string;
  options: string[]; status: DebateStatus; termination_reason: Reason | null; error_code: string | null;
  error_message: string | null; verdict: Verdict | null; verdict_option: string | null; final_score: number | null;
  rounds: Round[]; unresolved: Flag[]; citations: string[]; limits: Limits; usage: Usage;
  estimated_cost_usd: number; idempotency_key: string | null; correlation_id: string; trace_id: string;
  cancel_requested: boolean; created_at: string; started_at: string | null; finished_at: string | null;
  policy_version: string;
};
export type DebateEvent = {
  seq: number; span_id: string; kind: EventKind; actor: string; subject: string; outcome: EventOutcome;
  summary: string; detail: Record<string, unknown>; offset_ms: number; duration_ms: number; created_at: string;
};
export type DebaterInfo = { name: string; description: string; stance: string; may_abstain: boolean };
export type ScenarioInfo = {
  name: string; version: string; description: string; sample_question: string; options: string[];
  expected_reason: Reason; expected_verdict: Verdict | null; fault_scripted: boolean;
};
export type EvidenceItem = { id: string; title: string; text: string };
export type OpsSummary = {
  window: string; debates_total: number; debates_running: number; by_reason: Record<string, number>;
  latency_ms: { p50: number; p95: number; p99: number }; verdicts: Record<string, number>; average_rounds: number;
  round_limit_stops: number; debater_retries: number; invalid_positions: number; injection_flags: number;
  tokens_total: number; estimated_cost_usd: number;
};
export type ApiOperation = { path: string; method: string; summary: string };

export const isActive = (debate: Pick<Debate, "status">): boolean =>
  debate.status === "queued" || debate.status === "running";
