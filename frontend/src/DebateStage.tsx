import { useEffect, useState } from "react";
import { Play, ShieldCheck } from "lucide-react";
import {
  DEBATERS, debaterPosition, formatFlag, formatScore, positionLabel, scorePercent, scoreSummary, scoreTone,
  verdictHeadline, visibleRounds,
} from "./logic";
import type { Consensus, Debate, Round } from "./types";

const STEP_MS = 1400;
const OPTION_CLASSES = ["opt-a", "opt-b", "opt-c", "opt-d"];

function optionClass(debate: Debate, option: string | null): string {
  const index = option ? debate.options.indexOf(option) : -1;
  return index >= 0 ? OPTION_CLASSES[index % OPTION_CLASSES.length] : "opt-none";
}

/** Node positions on the 680 by 270 stage. Debaters on the left, the scorer in the middle, the verdict on the right. */
const DEBATER_POS: Record<string, { x: number; y: number }> = {
  proponent: { x: 110, y: 60 },
  skeptic: { x: 110, y: 135 },
  verifier: { x: 110, y: 210 },
};
const SCORER = { x: 360, y: 135 };
const VERDICT = { x: 595, y: 135 };

function edgePath(from: { x: number; y: number }, to: { x: number; y: number }): string {
  return `M${from.x + 56} ${from.y} C ${(from.x + to.x) / 2} ${from.y}, ${(from.x + to.x) / 2} ${to.y}, ${to.x - 42} ${to.y}`;
}

/** Inline SVG stage. The score ring fills to the consensus score; the dot moves only when motion is allowed. */
function Stage({ debate, round, consensus, animate, finished }: {
  debate: Debate; round: Round | undefined; consensus: Consensus | null; animate: boolean; finished: boolean;
}) {
  const score = consensus?.score ?? 0;
  const circumference = 2 * Math.PI * 38;
  const headline = verdictHeadline(debate);
  const verdictText = finished ? (debate.verdict === "consensus_reached" ? `Consensus: ${debate.verdict_option}` : headline.title) : "Pending";
  return <svg viewBox="0 0 680 270" role="img" className="debate-stage"
    aria-label={`Debate stage for round ${round?.round ?? 0}: ${scoreSummary(consensus)}`}>
    {DEBATERS.map((name) => {
      const from = DEBATER_POS[name];
      const position = debaterPosition(round, name);
      const path = edgePath(from, SCORER);
      return <g key={name}>
        <path d={path} className={`debate-edge ${position?.status === "invalid" ? "edge-invalid" : ""}`} fill="none" />
        {animate && position && <circle r="5" className="debate-dot">
          <animateMotion dur="1.6s" repeatCount="1" path={path} fill="freeze" />
        </circle>}
        <g transform={`translate(${from.x - 56} ${from.y - 34})`} className={`debater-card ${position ? optionClass(debate, position.option) : "opt-none"} status-${position?.status ?? "pending"}`}>
          <rect width="112" height="68" rx="10" />
          <text x="56" y="22" textAnchor="middle" className="card-name">{name}</text>
          <text x="56" y="45" textAnchor="middle" className="card-option">{position ? positionLabel(position) : "waiting"}</text>
          <text x="56" y="60" textAnchor="middle" className="card-meta">
            {position?.confidence !== null && position?.confidence !== undefined ? `confidence ${position.confidence.toFixed(2)}` : position?.status ?? ""}
          </text>
        </g>
      </g>;
    })}
    <g transform={`translate(${SCORER.x} ${SCORER.y})`} className={`scorer tone-${scoreTone(consensus)}`}>
      <circle r="44" className="score-track" />
      <circle r="38" className="score-ring" strokeDasharray={`${(score * circumference).toFixed(2)} ${circumference.toFixed(2)}`}
        transform="rotate(-90)" />
      <text y="-4" textAnchor="middle" className="score-value">{consensus ? formatScore(consensus.score) : "-"}</text>
      <text y="14" textAnchor="middle" className="score-label">score</text>
      <text y="62" textAnchor="middle" className="score-threshold">
        {consensus ? `threshold ${formatScore(consensus.threshold)}` : "scorer"}
      </text>
    </g>
    <path d={`M${SCORER.x + 46} ${SCORER.y} L ${VERDICT.x - 62} ${VERDICT.y}`} className="debate-edge" fill="none" />
    <g transform={`translate(${VERDICT.x - 62} ${VERDICT.y - 42})`} className={`verdict-node verdict-${finished ? debate.verdict ?? "failed" : "pending"}`}>
      <rect width="124" height="84" rx="12" />
      <text x="62" y="24" textAnchor="middle" className="card-name">verdict</text>
      <text x="62" y="50" textAnchor="middle" className="verdict-text">{verdictText.length > 18 ? verdictText.slice(0, 17) + "…" : verdictText}</text>
      <text x="62" y="70" textAnchor="middle" className="card-meta">{finished ? `${debate.rounds.length} of ${debate.limits.max_rounds} rounds` : "in progress"}</text>
    </g>
  </svg>;
}

/** Animated debate: reveals one round per step (instant with reduced motion), shows each round's score against the threshold. */
export default function DebateStage({ debate, animate }: { debate: Debate; animate: boolean }) {
  const total = debate.rounds.length;
  const finished = !(debate.status === "queued" || debate.status === "running");
  const [tick, setTick] = useState(animate ? 0 : total);
  const [focus, setFocus] = useState<number | null>(null);

  useEffect(() => {
    setTick(animate ? 0 : total);
    setFocus(null);
    // Reset only when a different debate is shown; the round count is handled below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debate.id, animate]);

  useEffect(() => {
    if (!animate) { setTick(total); return undefined; }
    if (tick >= total) return undefined;
    const timer = setTimeout(() => setTick((value) => value + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [animate, tick, total]);

  const revealed = visibleRounds(total, animate ? tick : total);
  const current = focus !== null ? Math.min(focus, Math.max(total - 1, 0)) : Math.max(revealed - 1, 0);
  const round = debate.rounds[current];
  const consensus = round?.consensus ?? null;

  if (total === 0) {
    return <div className="debate-stage-empty"><ShieldCheck size={18} /> No round has been recorded yet.</div>;
  }

  return <div className="debate-stage-wrap">
    <div className="stage-toolbar">
      <span className="eyebrow">ROUND {current + 1} OF {debate.limits.max_rounds}</span>
      <button className="secondary small" onClick={() => { setFocus(null); setTick(animate ? 0 : total); }}>
        <Play size={12} /> Replay
      </button>
    </div>
    <Stage debate={debate} round={round} consensus={consensus} animate={animate} finished={finished && revealed >= total} />
    <p className="stage-caption" aria-live="polite">
      {consensus ? `Round ${current + 1}: ${scoreSummary(consensus)}. ${consensus.reached ? "Reached the threshold." : "Below the threshold."}` : "Scoring this round."}
    </p>
    <div className="round-strip" role="group" aria-label="Rounds">
      {debate.rounds.map((item, index) => {
        const revealedNow = index < revealed;
        const percent = item.consensus ? scorePercent(item.consensus.score) : 0;
        const marker = item.consensus ? scorePercent(item.consensus.threshold) : 66;
        return <button key={item.round} className={`round-chip ${index === current ? "selected" : ""} ${revealedNow ? "" : "hidden-round"}`}
          onClick={() => setFocus(index)} disabled={!revealedNow} aria-pressed={index === current}>
          <span>Round {item.round}</span>
          <span className="mini-score" aria-hidden="true">
            <span className={`mini-fill tone-${scoreTone(item.consensus)}`} style={{ width: `${percent}%` }} />
            <span className="mini-marker" style={{ left: `${marker}%` }} />
          </span>
          <small>{item.consensus ? formatScore(item.consensus.score) : "-"}</small>
        </button>;
      })}
    </div>
  </div>;
}

/** Every revealed round: positions, the per-round score, revisions and flags. Text is untrusted and rendered as text. */
export function RoundTimeline({ debate, animate }: { debate: Debate; animate: boolean }) {
  return <ol className="round-timeline">
    {debate.rounds.map((item, index) => <li key={item.round}
      className={`round-card ${animate ? "reveal" : ""}`} style={{ animationDelay: `${Math.min(index, 4) * 120}ms` }}
      data-testid="round-card">
      <div className="round-head">
        <strong>Round {item.round}</strong>
        <span className={`tag tone-${scoreTone(item.consensus)}`}>{item.consensus ? (item.consensus.reached ? "reached" : item.consensus.tie ? "tie" : "open") : "pending"}</span>
      </div>
      <div className="position-list">
        {item.positions.map((position) => <article key={position.debater} className={`position ${position.status}`}>
          <div className="position-head">
            <strong>{position.debater}</strong>
            <span className={`position-status ${position.status}`}>{positionLabel(position)}</span>
          </div>
          <p className="position-text">{position.rationale || (position.problems.length ? `Rejected: ${position.problems.join(", ")}` : "No rationale given.")}</p>
          <small>{position.citations.length ? `Cites ${position.citations.join(", ")}` : "No citation"}{position.confidence !== null ? ` / confidence ${position.confidence.toFixed(2)}` : ""}</small>
        </article>)}
      </div>
      {item.consensus && <div className="round-score">
        <div className="score-bar" aria-hidden="true"><span className={`score-fill tone-${scoreTone(item.consensus)}`} style={{ width: `${scorePercent(item.consensus.score)}%` }} />
          <span className="score-mark" style={{ left: `${scorePercent(item.consensus.threshold)}%` }} /></div>
        <p>{scoreSummary(item.consensus)}. Score {formatScore(item.consensus.score)} against {formatScore(item.consensus.threshold)}.</p>
        {item.consensus.revisions.length > 0 && <small>Revised: {item.consensus.revisions.join(", ")}</small>}
        {item.consensus.flags.filter((flag) => flag.kind !== "uncited").length > 0 && <ul className="flag-list">
          {item.consensus.flags.filter((flag) => flag.kind !== "uncited").map((flag) => <li key={`${flag.debater}-${flag.kind}`}>
            <span className={`flag flag-${flag.kind}`}>{formatFlag(flag.kind)}</span> {flag.debater}: {flag.detail}</li>)}
        </ul>}
      </div>}
      {index === debate.rounds.length - 1 && debate.status === "running" && <small className="muted">Waiting for the next scoring step.</small>}
    </li>)}
  </ol>;
}
