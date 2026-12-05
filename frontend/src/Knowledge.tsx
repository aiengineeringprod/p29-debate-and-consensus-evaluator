import { ArrowRight, BookOpen, CheckCircle2, Code2, Gauge, Layers, ShieldCheck } from "lucide-react";
import { glossary, tools } from "./knowledge-data";

export const CODE_TABS: [string, string][] = [
  ["comparison", "Matched dataset, isolated single-agent/vote baselines, shared budgets and reference-label scorecards"],
  ["graph", "LangGraph wiring: debate_round, score_round and finish, with the conditional edges between them"],
  ["nodes", "Round, debater attempt, consensus scoring and finish nodes: budgets, retries and events"],
  ["runner", "Debate execution, hard deadline guard and the final persisted verdict"],
  ["scorer", "The pure consensus scorer: agreement, threshold, ties, revisions and flags"],
  ["proponent", "Debater one: argues for the best-supported option"],
  ["skeptic", "Debater two: challenges the leading case and must give a reason"],
  ["verifier", "Debater three: grounds every vote in cited evidence and may abstain"],
  ["debater-base", "Shared role specification, message building and position validation"],
  ["fixture", "The deterministic scripted debaters and fault injection used by default"],
  ["untrusted", "Instruction-like sentences are removed from rationales and counted"],
  ["budget", "Pure budget arithmetic: token reserves and the deadline"],
  ["store", "Tenant-scoped persistence of debates and the ordered event trail"],
  ["api", "HTTP routes, roles, identity checks and the error envelope"],
];

/** Inline SVG loop: debaters propose, the scorer measures, and the round either repeats or yields a verdict. */
export function DebateLoop({ animate }: { animate: boolean }) {
  const path = "M90 120 L300 120 L510 120";
  const back = "M510 120 C 510 30, 90 30, 90 120";
  return <figure className="infographic">
    <svg viewBox="0 0 600 180" role="img" aria-label="Debate loop: debaters propose, the scorer measures, the round repeats or ends">
      <path d={path} className="loop-rail" fill="none" />
      <path d={back} className="loop-rail loop-back" fill="none" />
      {[{ x: 90, label: "Debaters" }, { x: 300, label: "Scorer" }, { x: 510, label: "Verdict?" }].map((node) =>
        <g key={node.label} transform={`translate(${node.x} 120)`}>
          <circle r="36" className="loop-node" />
          <text y="5" textAnchor="middle" className="loop-label">{node.label}</text>
        </g>)}
      <text x="300" y="30" textAnchor="middle" className="loop-caption">no consensus and rounds left: repeat with peer positions shown</text>
      {animate && <circle r="6" className="loop-dot"><animateMotion dur="6s" repeatCount="indefinite" path={`${path} C 510 30, 90 30, 90 120`} /></circle>}
    </svg>
    <figcaption className="infographic-caption">Propose, score, then repeat or stop. Every lap spends one round of the limit.</figcaption>
  </figure>;
}

/** Scores against the threshold: the marker is where consensus begins. */
export function ScoreRail() {
  const examples: [string, number, string][] = [
    ["1 of 3 backs an option", 33, "open"], ["2 of 3 back an option (default 0.66)", 67, "reached"],
    ["3 of 3 back an option", 100, "reached"],
  ];
  return <figure className="infographic score-rail">
    {examples.map(([label, percent, tone]) => <div className="rail-row" key={label}>
      <span><strong>{label}</strong></span>
      <div className="rail-track" aria-hidden="true">
        <div className={`rail-fill tone-${tone}`} style={{ width: `${percent}%` }} />
        <span className="rail-marker" style={{ left: "66%" }} />
      </div>
    </div>)}
    <figcaption className="infographic-caption">The marker is the default 0.66 threshold. A tie for the lead never reaches it.</figcaption>
  </figure>;
}

export function VerdictChain() {
  return <div className="architecture" aria-label="Verdict sequence">
    {[["01", "Propose", "Debater returns JSON"], ["02", "Check", "Option, evidence and role rules"],
      ["03", "Score", "Pure scorer, no model"], ["04", "Repeat", "Only below threshold, within limit"], ["05", "Verdict", "Consensus or no consensus"]].map(
      ([number, title, caption], index, all) => <div className="arch-pair" key={number}>
        <div className={`arch-node node-${index % 4}`}><span>{number}</span><strong>{title}</strong><small>{caption}</small></div>
        {index < all.length - 1 && <ArrowRight className="flow-arrow" size={18} />}
      </div>)}
  </div>;
}

export default function Knowledge({ page, module, setModule, source }: {
  page: string; module: string; setModule: (module: string) => void; source: string;
}) {
  const animate = !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return <section className="fade-in">
    <div className="section-heading"><span className="eyebrow">KNOWLEDGE BASE / P29</span>
      <h1>{page}</h1><p>How three debaters reach a verdict without letting any single argument, or the loop itself, run unbounded.</p></div>
    {page === "About this Project" && <>
      <article className="hero knowledge-hero"><div><span className="pill">THEME / COLLABORATION</span>
        <h2>Three positions. One score.<br />A bounded verdict.</h2>
        <p>Debaters argue over a question for a capped number of rounds. A pure scorer measures agreement after each round. Consensus ends the debate; a split at the round limit is reported as no consensus with its disagreements listed.</p></div>
        <Gauge size={100} strokeWidth={1} /></article>
      <DebateLoop animate={animate} />
      <div className="knowledge-grid">
        <article className="card"><BookOpen className="teal" /><h2>Independent positions</h2>
          <p>Within a round each debater answers on its own. In later rounds it sees the previous positions as untrusted data and may revise.</p></article>
        <article className="card"><Layers className="teal" /><h2>A scorer that is not a model</h2>
          <p>Agreement is a count over validated positions. Invalid and abstained positions stay in the denominator, so they lower agreement instead of vanishing.</p></article>
        <article className="card"><ShieldCheck className="teal" /><h2>Validated before counted</h2>
          <p>Each position must match the schema, name a listed option, cite only corpus ids and meet its role rule. Identity fields are rejected outright.</p></article>
        <article className="card"><CheckCircle2 className="teal" /><h2>Honest outcomes</h2>
          <p>A split at the round limit is a completed no_consensus verdict. A lost reply is unknown_outcome and is not retried, so the record never claims more than happened.</p></article>
      </div>
      <div className="section-subheading"><div><span className="eyebrow">THRESHOLD</span><h2>What counts as consensus</h2></div></div>
      <ScoreRail />
      <div className="section-subheading"><div><span className="eyebrow">VERDICT PATH</span><h2>From position to verdict</h2></div></div>
      <VerdictChain />
      <div className="card scenario-note"><Gauge className="teal" /><div><h2>Replay the scenarios</h2>
        <p>Ten versioned scenarios cover unanimity, convergence in round two, a persistent split, a fabricated citation, an injected rationale, an abstention, a timeout that recovers, exhausted retries and a lost reply. Each ends at its expected verdict or reason.</p></div></div>
    </>}
    {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
      <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
        <h2>{term}</h2><p>{definition}</p></article>)}</div>}
    {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
      <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
        <h2>{name}</h2><p>{description}</p></article>)}</div>}
    {page === "Code Explained" && <>
      <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
        <p>These are allowlisted backend source files, read from the API. Configuration and secrets are never exposed.</p></div></div>
      <div className="tabs" role="tablist">{CODE_TABS.map(([name]) =>
        <button key={name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}</button>)}</div>
      <div className="code-caption">{CODE_TABS.find(([name]) => name === module)?.[1]}</div>
      <pre className="source-code"><code>{source || "Connect to the API to load source."}</code></pre>
    </>}
  </section>;
}
