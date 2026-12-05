import { useEffect, useState } from "react";
import { GitCompareArrows, Play } from "lucide-react";
import { formatMs } from "./logic";
import type { Session } from "./types";
import "./comparison.css";

type Strategy = "single_agent" | "debate" | "independent_vote";
type Case = {
  question_id: string; reference_option: string; option: string | null; correct: boolean;
  status: string; termination_reason: string; disagreement: boolean | null;
  usage: { debater_calls: number; tokens_in: number; tokens_out: number }; usage_complete: boolean; latency_ms: number;
};
type Scorecard = {
  strategy: Strategy; questions: number; correct: number; correctness: number; disagreement_rate: number | null;
  observed_questions: number; failed_questions: number; reported_tokens: number; usage_complete: boolean;
  estimated_cost_usd: number; cases: Case[];
};
export type ComparisonView = {
  id: string; status: "queued" | "running" | "completed" | "failed"; error_code: string | null;
  report: {
    dataset_version: string; dataset_sha256: string; provider: string; seed: number;
    question_order: string[]; scorecards: Scorecard[];
  } | null;
};
type Dataset = { version: string; description: string; questions: { id: string; question: string }[] };
type Api = <T>(path: string, init?: RequestInit) => Promise<T>;
const LABELS: Record<Strategy, string> = {
  single_agent: "Single agent", debate: "Debate", independent_vote: "Independent vote",
};

export default function Comparison({ api, session, onError }: { api: Api; session: Session; onError: (message: string) => void }) {
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [history, setHistory] = useState<ComparisonView[]>([]);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [seed, setSeed] = useState(29);
  const [purpose, setPurpose] = useState("Compare collaboration strategies");
  const [rounds, setRounds] = useState(3);
  const fail = (error: unknown) => onError(error instanceof Error ? error.message : "Comparison request failed");
  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    api<Dataset>("/api/v1/comparison-dataset").then((value) => { if (!disposed) setDataset(value); })
      .catch((error: unknown) => { if (!disposed) onError(error instanceof Error ? error.message : "Dataset unavailable"); });
    const load = async () => {
      try {
        const values = await api<ComparisonView[]>("/api/v1/comparisons");
        if (!disposed) setHistory(values);
      } catch (error) {
        if (!disposed) onError(error instanceof Error ? error.message : "Comparison history unavailable");
      }
      if (!disposed) timer = setTimeout(() => { void load(); }, 800);
    };
    void load();
    return () => { disposed = true; clearTimeout(timer); };
  }, [api, onError]);
  const current = history.find((item) => item.id === selected) ?? history[0];
  const start = async () => {
    if (!dataset) return;
    setBusy(true);
    try {
      const value = await api<ComparisonView>("/api/v1/comparisons", {
        method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          tenant_id: session.tenant_id, caller_id: session.caller_id, purpose, dataset_version: dataset.version,
          seed, max_rounds: rounds, token_budget: 20000, deadline_seconds: 10, max_retries: 2,
        }),
      });
      setSelected(value.id);
      setHistory((previous) => [value, ...previous.filter((item) => item.id !== value.id)]);
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  };
  return <section className="fade-in">
    <div className="page-title"><div><span className="eyebrow">MATCHED DATASET / THREE STRATEGIES</span>
      <h1>Strategy comparison</h1><p>Single-agent inference, bounded peer debate, and one independent vote from each debater.</p>
    </div><GitCompareArrows size={36} className="teal" /></div>
    <article className="card">
      <p>{dataset?.description ?? "Loading the versioned dataset..."}</p>
      <p className="muted">Same questions, corpus and seeded order. Each strategy gets 20,000 tokens and 10 seconds for the whole dataset.
        Seed controls order, not live model sampling. Reference labels are curated teaching fixtures, not business advice.</p>
      <form className="form-grid" onSubmit={(event) => { event.preventDefault(); void start(); }}>
        <label>Comparison purpose<input required minLength={5} maxLength={200} value={purpose} onChange={(e) => setPurpose(e.target.value)} /></label>
        <label>Question-order seed<input type="number" min={0} max={2147483647} step={1} value={seed} onChange={(e) => setSeed(Number(e.target.value))} required /></label>
        <label>Debate rounds<input type="number" min={1} max={5} step={1} value={rounds} onChange={(e) => setRounds(Number(e.target.value))} required /></label>
        <button className="primary" disabled={busy || !dataset || session.role === "reader"}><Play size={14} />Run comparison</button>
      </form>
    </article>
    {history.length > 0 && <label className="comparison-history">Comparison history<select value={current?.id ?? ""} onChange={(e) => setSelected(e.target.value)}>
      {history.map((item) => <option key={item.id} value={item.id}>{item.id.slice(0, 8)} / {item.status}</option>)}
    </select></label>}
    {current && <p role="status">Comparison {current.status}{current.error_code ? `: ${current.error_code}` : ""}</p>}
    {current?.report && <>
      <div className="comparison-scorecards" data-testid="comparison-scorecards">
        {current.report.scorecards.map((card) => <article className="card" key={card.strategy}>
          <h2>{LABELS[card.strategy]}</h2>
          <svg viewBox="0 0 200 24" role="img" aria-label={`${LABELS[card.strategy]} correctness ${Math.round(card.correctness * 100)} percent`}>
            <rect width="200" height="24" rx="5" fill="var(--surface-2, #1b2a36)" />
            <rect className="comparison-bar" width={card.correctness * 200} height="24" rx="5" fill="#3ad2ad" />
          </svg>
          <p><strong>{card.correct}/{card.questions}</strong> reference labels matched</p>
          <p>Disagreement: {card.disagreement_rate === null ? "Not observed" : `${Math.round(card.disagreement_rate * 100)}%`} ({card.observed_questions} observed)</p>
          <p>{card.reported_tokens.toLocaleString()} reported tokens / ${card.estimated_cost_usd.toFixed(5)} estimated</p>
          <p>{card.failed_questions} failed questions / usage {card.usage_complete ? "complete" : "incomplete: provider charges may be unknown"}</p>
        </article>)}
      </div>
      <p className="muted">Correctness includes all questions: missing answers count as incorrect. Disagreement measures distinct valid final-round positions;
        a single agent cannot express inter-agent dissent. Failed calls may have unreported token charges.</p>
      <div className="card comparison-results"><table><thead><tr><th>Question</th><th>Strategy</th><th>Reference / decision</th><th>Outcome</th><th>Calls / tokens</th><th>Latency</th></tr></thead>
        <tbody>{current.report.scorecards.flatMap((card) => card.cases.map((item) => <tr key={`${card.strategy}-${item.question_id}`}>
          <td>{item.question_id}</td><td>{LABELS[card.strategy]}</td><td>{item.reference_option} / {item.option ?? "No answer"}</td>
          <td>{item.correct ? "Matches reference" : item.termination_reason}</td>
          <td>{item.usage.debater_calls} / {item.usage.tokens_in + item.usage.tokens_out}{!item.usage_complete && " (partial)"}</td><td>{formatMs(item.latency_ms)}</td>
        </tr>))}</tbody></table></div>
      <p className="muted">Dataset {current.report.dataset_version} / seed {current.report.seed} / provider {current.report.provider}<br />
        Digest {current.report.dataset_sha256}</p>
    </>}
  </section>;
}
