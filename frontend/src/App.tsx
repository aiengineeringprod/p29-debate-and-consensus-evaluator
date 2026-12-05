import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, BookOpen, Braces, ChevronRight, CircleHelp, Code2, ExternalLink, Gauge, Layers, ListTree,
  LogOut, Network, Play, ShieldCheck, Square, Users, X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import DebateStage, { RoundTimeline } from "./DebateStage";
import Knowledge from "./Knowledge";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import Comparison from "./Comparison";
import {
  budgetMeters, describeDebate, eventsOfKind, formatFlag, formatMs, formatReason, formatStatus, inRange, KIND_LABELS,
  shortId, validatePurpose, validateQuestion, verdictHeadline,
} from "./logic";
import { isActive } from "./types";
import type {
  ApiOperation, DebaterInfo, Debate, DebateEvent, OpsSummary, ScenarioInfo, Session,
} from "./types";

const KNOWLEDGE_PAGES = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const WRITER_ROLES = ["operator", "steward"];
const DEFAULT_LIMITS = { rounds: 3, threshold: 0.66, tokens: 6000, deadline: 10, retries: 2 };
const REDUCED_MOTION = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

const message = (failure: unknown, fallback: string) => (failure instanceof Error ? failure.message : fallback);

function Badge({ debate }: { debate: Debate }) {
  const tone = debate.verdict === "consensus_reached" ? "completed" : debate.status === "failed" ? "failed" : debate.status;
  const label = debate.termination_reason ? formatReason(debate.termination_reason) : formatStatus(debate.status);
  return <span className={`status status-${tone}`}><span />{label}</span>;
}

function VerdictBanner({ debate }: { debate: Debate }) {
  const headline = verdictHeadline(debate);
  return <div className={`verdict-banner tone-${headline.tone}`} role="status" data-testid="verdict">
    <strong>{headline.title}</strong><span>{headline.detail}</span>
  </div>;
}

function EventTrail({ events }: { events: DebateEvent[] }) {
  if (events.length === 0) return <p className="muted">No events yet.</p>;
  return <ol className="event-trail">
    {events.map((event) => <li key={event.seq} className={`event-row event-${event.outcome}`}>
      <span className="event-seq">{String(event.seq).padStart(2, "0")}</span>
      <span className="kind-chip">{KIND_LABELS[event.kind]}</span>
      <div><strong>{event.subject}</strong><small>{event.actor} / {event.outcome} / {event.summary}</small></div>
      <small className="event-time">{formatMs(event.offset_ms)}</small>
    </li>)}
  </ol>;
}

function DebateDetail({ debate, events, writer, onCancel }: {
  debate: Debate; events: DebateEvent[]; writer: boolean; onCancel: (id: string) => void;
}) {
  const active = isActive(debate);
  const animate = !REDUCED_MOTION();
  const unresolved = debate.unresolved;
  return <>
    <div className="card-heading"><div><span className="eyebrow">DEBATE {shortId(debate.id)} / {debate.scenario}</span>
      <h2>{debate.question_preview}</h2></div><Badge debate={debate} /></div>
    <p className="outcome-line" role="status">{describeDebate(debate)}</p>
    <VerdictBanner debate={debate} />
    <h3 className="sub-heading">Animated debate</h3>
    <DebateStage debate={debate} animate={animate} />
    <h3 className="sub-heading">Rounds, positions and scores</h3>
    <RoundTimeline debate={debate} animate={animate} />
    <h3 className="sub-heading">Unresolved disagreements</h3>
    {unresolved.length === 0 ? <p className="muted">None. {debate.verdict === "consensus_reached" ? "The verdict carries no open dissent." : "Nothing is open yet."}</p>
      : <ul className="flag-list">{unresolved.map((flag) => <li key={`${flag.debater}-${flag.kind}-${flag.detail}`}>
        <span className={`flag flag-${flag.kind}`}>{formatFlag(flag.kind)}</span> {flag.debater}: {flag.detail}</li>)}</ul>}
    <h3 className="sub-heading">Budgets</h3>
    <div className="meter-grid">{budgetMeters(debate, active).map((meter) => <div className={`meter meter-${meter.tone}`} key={meter.key} data-meter={meter.key}>
      <span>{meter.label}</span><strong>{meter.used} of {meter.limit}</strong>
      <div className="meter-track" aria-hidden="true"><div style={{ width: `${Math.round(meter.ratio * 100)}%` }} /></div>
      <small>{meter.unit}</small></div>)}</div>
    <div className="receipt-footer"><span>Trace {debate.trace_id.slice(0, 16)} / correlation {debate.correlation_id.slice(0, 12)}</span>
      {active && writer && <button className="danger small" onClick={() => onCancel(debate.id)}><Square size={12} /> Cancel</button>}</div>
    {debate.citations.length > 0 && <small className="cites">Final cites: {debate.citations.join(", ")}</small>}
    <div className="knowledge-grid detail-grid">
      <article className="card"><h3><ListTree size={14} /> Event trail</h3><EventTrail events={events} /></article>
      <article className="card"><h3><ShieldCheck size={14} /> Gates and guards</h3>
        {eventsOfKind(events, "guard").length === 0 && eventsOfKind(events, "debater").every((event) => event.outcome === "ok")
          ? <p className="muted">No guard fired. Every debater position was valid on its first attempt.</p>
          : <ul className="evidence-list">{events.filter((event) => event.kind === "guard" || event.outcome === "invalid" || event.outcome === "retried").map((event) =>
            <li key={event.seq}><span className={`audit-dot audit-${event.outcome === "invalid" ? "denied" : "allowed"}`} />
              <div><strong>{event.subject}</strong><small>{event.actor} / {event.outcome} / {event.summary}</small></div></li>)}</ul>}
        <p className="muted">Usage: {debate.usage.rounds} rounds, {debate.usage.debater_calls} debater calls, {debate.usage.retries} retries, {debate.usage.invalid_positions} rejected positions, {debate.usage.injection_flags} injection flags, ${debate.estimated_cost_usd.toFixed(5)} estimated.</p>
      </article>
    </div>
    {!writer && <p className="muted">Your role can read debates but not start or cancel them.</p>}
  </>;
}

export default function App() {
  const [page, setPage] = useState("Debate Lab");
  const [key, setKey] = useState("");
  const [keyDraft, setKeyDraft] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [debates, setDebates] = useState<Debate[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [events, setEvents] = useState<DebateEvent[]>([]);
  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [debaters, setDebaters] = useState<DebaterInfo[]>([]);
  const [ops, setOps] = useState<OpsSummary | null>(null);
  const [purpose, setPurpose] = useState("Decide a travel-policy exception");
  const [question, setQuestion] = useState("Should the outage flight be approved while the audit is open?");
  const [scenario, setScenario] = useState("persistent-split");
  const [limits, setLimits] = useState(DEFAULT_LIMITS);
  const [module, setModule] = useState("graph");
  const [source, setSource] = useState("");
  const [operations, setOperations] = useState<ApiOperation[]>([]);
  const [swagger, setSwagger] = useState(false);

  const api = useCallback(async <T,>(path: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(path, {
      ...init,
      headers: { "Content-Type": "application/json", "X-API-Key": key, ...init?.headers },
    });
    const data = response.status === 204 ? null : await response.json();
    if (!response.ok) throw new Error(`${data?.error?.code || response.status}: ${data?.error?.message || "Request failed"}`);
    return data as T;
  }, [key]);

  const refreshDebates = useCallback(async () => {
    try { setDebates(await api<Debate[]>("/api/v1/debates?limit=30")); } catch (failure) { setError(message(failure, "Debate refresh failed")); }
  }, [api]);

  // Debate list: fast polling while anything is active, slow otherwise.
  useEffect(() => {
    if (!session) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      let active = false;
      try {
        const result = await api<Debate[]>("/api/v1/debates?limit=30");
        if (!disposed) { setDebates(result); active = result.some(isActive); }
      } catch (failure) { if (!disposed) setError(message(failure, "Debate refresh failed")); }
      if (!disposed) timer = setTimeout(() => { void tick(); }, active ? 600 : 3000);
    };
    void tick();
    return () => { disposed = true; clearTimeout(timer); };
  }, [api, session]);

  const selectedDebate = debates.find((debate) => debate.id === selectedId) ?? debates[0];
  const selectedActive = selectedDebate ? isActive(selectedDebate) : false;
  useEffect(() => {
    if (!session || !selectedDebate) { setEvents([]); return; }
    let disposed = false;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const trail = await api<DebateEvent[]>(`/api/v1/debates/${selectedDebate.id}/events`);
        if (!disposed) setEvents(trail);
      } catch (failure) { if (!disposed) setError(message(failure, "Trail refresh failed")); }
      if (!disposed && selectedActive) timer = setTimeout(() => { void load(); }, 500);
    };
    void load();
    return () => { disposed = true; clearTimeout(timer); };
  }, [api, session, selectedDebate?.id, selectedActive]);

  useEffect(() => {
    if (!session) return;
    api<ScenarioInfo[]>("/api/v1/scenarios").then(setScenarios).catch((failure: unknown) => setError(message(failure, "Scenarios unavailable")));
    api<DebaterInfo[]>("/api/v1/debaters").then(setDebaters).catch((failure: unknown) => setError(message(failure, "Debaters unavailable")));
  }, [api, session]);

  useEffect(() => {
    if (page !== "Operations" || !session) return;
    let disposed = false;
    const load = () => api<OpsSummary>("/api/v1/ops/summary").then((summary) => { if (!disposed) setOps(summary); })
      .catch((failure: unknown) => { if (!disposed) setError(message(failure, "Summary unavailable")); });
    void load();
    const timer = setInterval(() => { void load(); }, 4000);
    return () => { disposed = true; clearInterval(timer); };
  }, [api, page, session]);

  useEffect(() => {
    if (page !== "Code Explained" || !session) return;
    let disposed = false;
    setSource("");
    api<{ source: string }>(`/api/v1/code/${module}`).then((result) => { if (!disposed) setSource(result.source); })
      .catch((failure: unknown) => { if (!disposed) setError(message(failure, "Source loading failed")); });
    return () => { disposed = true; };
  }, [api, module, page, session]);

  useEffect(() => {
    if (page !== "API Explorer") return;
    let disposed = false;
    api<{ paths: Record<string, Record<string, { summary?: string }>> }>("/openapi.json").then((schema) => {
      if (!disposed) setOperations(Object.entries(schema.paths).flatMap(([path, methods]) =>
        Object.entries(methods).filter(([method]) => ["get", "post", "delete"].includes(method))
          .map(([method, operation]) => ({ path, method, summary: operation.summary || path }))));
    }).catch((failure: unknown) => { if (!disposed) setError(message(failure, "OpenAPI loading failed")); });
    return () => { disposed = true; };
  }, [api, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError("");
    try {
      const response = await fetch("/api/v1/session", { headers: { "X-API-Key": keyDraft } });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || "Connection failed");
      setKey(keyDraft); setKeyDraft(""); setSession(result);
    } catch (failure) { setError(message(failure, "Connection failed")); }
    finally { setBusy(false); }
  };

  const chooseScenario = (name: string) => {
    setScenario(name);
    const sample = scenarios.find((item) => item.name === name)?.sample_question;
    if (sample) setQuestion(sample);
  };

  const start = async (event: FormEvent) => {
    event.preventDefault();
    if (!session) return;
    const problem = validateQuestion(question) ?? validatePurpose(purpose);
    const limitProblem = !inRange(limits.rounds, 1, 5) ? "Rounds must be 1 to 5."
      : !inRange(limits.threshold, 0.5, 1) ? "Threshold must be 0.5 to 1.0."
      : !inRange(limits.tokens, 500, 20000) ? "Tokens must be 500 to 20000."
      : !inRange(limits.deadline, 1, 30) ? "Deadline must be 1 to 30 seconds."
      : !inRange(limits.retries, 0, 3) ? "Retries must be 0 to 3." : null;
    if (problem || limitProblem) { setError(problem || limitProblem || ""); return; }
    setBusy(true); setError("");
    try {
      const debate = await api<Debate>("/api/v1/debates", {
        method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() },
        body: JSON.stringify({
          tenant_id: session.tenant_id, caller_id: session.caller_id, purpose, question, scenario,
          max_rounds: limits.rounds, consensus_threshold: limits.threshold, token_budget: limits.tokens,
          deadline_seconds: limits.deadline, max_retries: limits.retries,
        }),
      });
      setSelectedId(debate.id);
      setDebates((previous) => [debate, ...previous.filter((item) => item.id !== debate.id)]);
    } catch (failure) { setError(message(failure, "Debate could not start")); }
    finally { setBusy(false); }
  };

  const cancel = async (id: string) => {
    try {
      await api(`/api/v1/debates/${id}/cancel`, { method: "POST" });
      await refreshDebates();
    } catch (failure) { setError(message(failure, "Cancellation failed")); }
  };

  const writer = session ? WRITER_ROLES.includes(session.role) : false;
  const activeCount = debates.filter(isActive).length;
  const lastFinished = debates.find((debate) => !isActive(debate));
  const nav = (label: string, Icon: LucideIcon, sub = false) => <button key={label}
    className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
    aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
    <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}</button>;
  const knowledgeIcons: LucideIcon[] = [BookOpen, BookOpen, Code2, Layers, BookOpen, Braces];

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Network size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
      <div className="project-switch"><span className="project-icon">29</span><div>Debate and Consensus<small>Volume 05 / Project 29</small></div><ChevronRight size={15} /></div>
      <nav aria-label="Main navigation">
        <span className="nav-label">WORKSPACE</span>
        {nav("Debate Lab", Users)}{nav("Strategy Comparison", Layers)}{nav("Debates", ListTree)}{nav("Operations", Activity)}
        <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
        {KNOWLEDGE_PAGES.map((label, index) => nav(label, knowledgeIcons[index], true))}
      </nav>
      <div className="sidebar-bottom">
        {nav("Check My Understanding", CircleHelp)}
        <div className="environment"><span className={`connection-dot ${session ? "online" : ""}`} />
          <div>{session ? "Connected workspace" : "Workspace disconnected"}<small>{session ? `${session.tenant_id} / ${session.role}` : "Connect with your API key"}</small></div>
          {session && <button className="icon-button" aria-label="Disconnect" onClick={() => {
            setKey(""); setSession(null); setDebates([]); setSelectedId(""); setEvents([]); setOps(null);
          }}><LogOut size={15} /></button>}</div>
      </div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div>Projects <ChevronRight size={13} /> <span>P29</span><ChevronRight size={13} /><strong>{page}</strong></div>
        <span className="top-label"><ShieldCheck size={14} /> Tenant-scoped, deny by default</span></header>
      <main>
        {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
        {!session && <form className="connection-card card" onSubmit={(event) => { void connect(event); }}>
          <div><strong>Connect to your learning workspace</strong><p>Use the key from your local .env (P29_OPERATOR_KEY or P29_READER_KEY). The key stays in memory and is cleared on refresh.</p></div>
          <label className="sr-only" htmlFor="api-key">API key</label>
          <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key" value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
          <button className="primary" disabled={busy}>{busy ? "Connecting..." : "Connect"}</button>
        </form>}

        {page === "Strategy Comparison" && session && <Comparison api={api} session={session} onError={setError} />}
        {page === "Strategy Comparison" && !session && <p className="notice">Connect to run or inspect comparisons.</p>}
        {page === "Debate Lab" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">PROJECT 29 / DEBATE</span><h1>Three debaters. One score. A bounded verdict.</h1>
            <p>Each round the debaters take positions, the scorer measures agreement, and the debate either reaches consensus or ends at the round limit with its disagreements listed.</p></div>
            <span className="chapter-tag"><Gauge size={14} /> {session?.provider === "azure" ? "Azure OpenAI" : "Scripted fixture debaters"}</span></div>
          <div className="stat-grid">
            {[["DEBATES", String(debates.length).padStart(2, "0"), "Visible to your tenant", ListTree],
              ["ACTIVE", String(activeCount), activeCount ? "Debate is live" : "Nothing running", Activity],
              ["LAST VERDICT", lastFinished ? verdictHeadline(lastFinished).title : "-", lastFinished ? lastFinished.scenario : "No finished debate", ShieldCheck],
              ["POLICY", session?.policy_version ?? "-", session ? `Role ${session.role}` : "Connect first", Braces]].map(([label, value, caption, Icon]) => {
              const MetricIcon = Icon as LucideIcon;
              return <article className="stat-card" key={String(label)}><span>{String(label)}<MetricIcon size={16} /></span><strong>{String(value)}</strong><small>{String(caption)}</small></article>;
            })}
          </div>
          <div className="lab-grid">
            <article className="card configuration">
              <div className="card-heading"><div><span className="eyebrow">01 / START</span><h2>Start a bounded debate</h2></div><Play size={20} className="teal" /></div>
              {!writer && session && <div className="notice">Your role ({session.role}) can read debates but not start them. Use an operator key.</div>}
              <form onSubmit={(event) => { void start(event); }} className="ingest-form">
                <label>Question<textarea aria-label="Question" rows={3} maxLength={500} value={question} onChange={(event) => setQuestion(event.target.value)} /></label>
                <div className="form-grid">
                  <label>Purpose<input aria-label="Purpose" value={purpose} minLength={5} maxLength={200} onChange={(event) => setPurpose(event.target.value)} /></label>
                  <label>Scenario<select aria-label="Scenario" value={scenario} onChange={(event) => chooseScenario(event.target.value)}>
                    {scenarios.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
                  </select></label>
                </div>
                <p className="muted scenario-desc">{scenarios.find((item) => item.name === scenario)?.description ?? "Scenarios load after you connect."}</p>
                <div className="limit-grid">
                  {([["rounds", "Rounds", 1, 5, 1], ["threshold", "Threshold", 0.5, 1, 0.01], ["tokens", "Tokens", 500, 20000, 100],
                    ["deadline", "Deadline (s)", 1, 30, 1], ["retries", "Retries", 0, 3, 1]] as const).map(([field, label, min, max, step]) =>
                    <label key={field}>{label}<input aria-label={label} type="number" min={min} max={max} step={step} value={limits[field]}
                      onChange={(event) => setLimits({ ...limits, [field]: Number(event.target.value) })} /></label>)}
                </div>
                <button className="primary" disabled={!session || busy || !writer}><Play size={14} /> {busy ? "Starting..." : "Start debate"}</button>
              </form>
              <div className="boundary-note"><ShieldCheck size={15} /><p>The UI sends an Idempotency-Key with every start. Positions are validated before they count, and the scorer is not a model.</p></div>
            </article>
            <article className="card evidence-panel">
              {selectedDebate ? <DebateDetail debate={selectedDebate} events={events} writer={writer} onCancel={(id) => { void cancel(id); }} />
                : <div className="empty"><Users /><h3>No debate selected</h3><p>Start a debate, or pick one from the history below.</p></div>}
            </article>
          </div>
          <div className="section-subheading"><div><span className="eyebrow">RECENT DEBATES</span><h2>Debate history</h2></div></div>
          <DebatesTable debates={debates} selectedId={selectedDebate?.id ?? ""} onSelect={setSelectedId} />
        </section>}

        {page === "Debates" && <section className="fade-in">
          <div className="section-heading"><span className="eyebrow">TENANT-SCOPED / ROUNDS / SCORES</span><h1>Debates</h1>
            <p>Every debate in this tenant with its verdict and termination reason. Other tenants' debates are not listed or addressable.</p></div>
          <div className="history-layout">
            <div className="card history-table"><DebatesTable debates={debates} selectedId={selectedDebate?.id ?? ""} onSelect={setSelectedId} /></div>
            <article className="card evidence-panel">
              {selectedDebate ? <DebateDetail debate={selectedDebate} events={events} writer={writer} onCancel={(id) => { void cancel(id); }} />
                : <div className="empty"><ListTree /><h3>Select a debate</h3><p>Its rounds, scores, verdict and event trail appear here.</p></div>}
            </article>
          </div>
        </section>}

        {page === "Operations" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">OPERATIONS / 24 HOURS / TENANT</span><h1>Operations</h1>
            <p>Latency percentiles, verdicts, rounds, round-limit stops, retries, rejected positions and estimated cost. Refreshes every four seconds.</p></div></div>
          {!ops ? <div className="empty card"><Activity /><h3>Loading</h3></div> : <>
            <div className="stat-grid">
              {[["P50 LATENCY", formatMs(ops.latency_ms.p50), "Finished debates"], ["P95 LATENCY", formatMs(ops.latency_ms.p95), "Finished debates"],
                ["P99 LATENCY", formatMs(ops.latency_ms.p99), "Finished debates"], ["DEBATES (24H)", String(ops.debates_total), `${ops.debates_running} active`]].map(([label, value, caption]) =>
                <article className="stat-card" key={label}><span>{label}</span><strong>{value}</strong><small>{caption}</small></article>)}
            </div>
            <div className="stat-grid">
              {[["CONSENSUS", String(ops.verdicts.consensus_reached ?? 0), `${ops.verdicts.no_consensus ?? 0} no consensus`],
                ["AVERAGE ROUNDS", ops.average_rounds.toFixed(2), `${ops.round_limit_stops} stopped at the limit`],
                ["REJECTED POSITIONS", String(ops.invalid_positions), `${ops.injection_flags} injection flags removed`],
                ["TOKENS / COST", String(ops.tokens_total), `$${ops.estimated_cost_usd.toFixed(5)} estimated, ${ops.debater_retries} retries`]].map(([label, value, caption]) =>
                <article className="stat-card" key={label}><span>{label}</span><strong>{value}</strong><small>{caption}</small></article>)}
            </div>
            <div className="card reasons-card"><h2>Termination reasons</h2>
              {Object.keys(ops.by_reason).length === 0 ? <p className="muted">No finished debates in this window.</p> :
                Object.entries(ops.by_reason).map(([reason, count]) => <div className="reason-row" key={reason}>
                  <span>{formatReason(reason)}</span><div className="reason-bar"><span style={{ width: `${Math.round((count / Math.max(1, ops.debates_total)) * 100)}%` }} /></div><strong>{count}</strong>
                </div>)}
            </div>
          </>}
          <div className="knowledge-grid ops-grid">
            <article className="card"><h2>Debaters</h2><table className="mini-table"><tbody>
              {debaters.map((debater) => <tr key={debater.name}><td><code>{debater.name}</code></td><td>{debater.stance}</td>
                <td>{debater.may_abstain ? <span className="tag">may abstain</span> : <span className="tag">must commit</span>}</td></tr>)}
            </tbody></table></article>
            <article className="card"><h2>Scenario catalogue</h2><table className="mini-table"><tbody>
              {scenarios.map((item) => <tr key={item.name}><td><code>{item.name}</code></td><td>{formatReason(item.expected_reason)}</td>
                <td><button className="text-button" onClick={() => { chooseScenario(item.name); setPage("Debate Lab"); }}>Use</button></td></tr>)}
            </tbody></table></article>
          </div>
        </section>}

        {page === "API Explorer" && <section className="fade-in">
          <div className="page-title"><div><span className="eyebrow">VERSIONED CONTRACTS / OPENAPI 3.1</span><h1>API Explorer</h1><p>Every operation below is loaded from the running backend's OpenAPI schema.</p></div>
            <a className="secondary" href="/docs" target="_blank" rel="noreferrer">Open Swagger <ExternalLink size={14} /></a></div>
          <div className="notice">Send X-API-Key on protected routes. Swagger authorization is separate and is not persisted.</div>
          <div className="api-list">{operations.map((operation) => <article className="card api-row" key={`${operation.method}${operation.path}`}>
            <span className={`http-method ${operation.method}`}>{operation.method.toUpperCase()}</span><div><code>{operation.path}</code><p>{operation.summary}</p></div><Braces size={18} className="muted" />
          </article>)}</div>
          <button className="primary" onClick={() => setSwagger(!swagger)}>{swagger ? "Hide" : "Show"} interactive Swagger</button>
          {swagger && <iframe className="swagger-frame" title="Interactive Swagger API documentation" src="/docs" />}
          <div className="knowledge-grid api-examples"><article className="card"><h2>Start a debate</h2><pre>{JSON.stringify({
            tenant_id: session?.tenant_id || "learning-lab", caller_id: session?.caller_id || "local-operator",
            purpose: "Decide a travel-policy exception", question: "Should the outage flight be approved while the audit is open?",
            scenario: "persistent-split", max_rounds: 3, consensus_threshold: 0.66, token_budget: 6000, deadline_seconds: 10, max_retries: 2,
          }, null, 2)}</pre><p className="muted">Send an Idempotency-Key header. Repeat it with the same body to get the same debate.</p></article>
          <article className="card"><h2>Verdicts and codes</h2>
            <p><b>consensus_reached</b> with an option (completed)</p><p><b>no_consensus</b> at the round limit, with unresolved disagreements (completed)</p>
            <p><b>budget_exhausted</b> BUDGET_EXHAUSTED</p><p><b>timed_out</b> DEADLINE_EXCEEDED</p><p><b>cancelled</b> RUN_CANCELLED</p>
            <p><b>dependency_failed</b> DEPENDENCY_TIMEOUT / DEPENDENCY_UNAVAILABLE</p><p><b>unknown_outcome</b> UNKNOWN_REMOTE_OUTCOME</p>
            <p><b>HTTP</b> 401 AUTHENTICATION_REQUIRED, 403 IDENTITY_MISMATCH / ROLE_REQUIRED, 404 DEBATE_NOT_FOUND / SCENARIO_NOT_FOUND, 409 IDEMPOTENCY_CONFLICT / DEBATE_TERMINAL, 422 VALIDATION_FAILED, 429 CAPACITY_EXHAUSTED</p></article></div>
        </section>}

        {KNOWLEDGE_PAGES.includes(page) && page !== "API Explorer" && <Knowledge page={page} module={module} setModule={setModule} source={source} />}
        {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
        <footer><span>P29 / Debate and Consensus Evaluator</span><span>Learning project. Scripted debaters by default. No production certification.</span></footer>
      </main>
    </div>
  </div>;
}

function DebatesTable({ debates, selectedId, onSelect }: { debates: Debate[]; selectedId: string; onSelect: (id: string) => void }) {
  if (debates.length === 0) return <div className="empty"><Users /><h3>No debates yet</h3><p>Start one in Debate Lab to see its rounds.</p></div>;
  return <table><thead><tr><th>Debate</th><th>Verdict</th><th>Rounds</th><th>Score</th><th>Started</th></tr></thead><tbody>
    {debates.map((debate) => <tr key={debate.id} className={debate.id === selectedId ? "selected-row" : ""}>
      <td><button className="text-button" onClick={() => onSelect(debate.id)}>{debate.question_preview}</button><small>{shortId(debate.id)} / {debate.scenario}</small></td>
      <td><Badge debate={debate} />{debate.error_code && <small>{debate.error_code}</small>}</td>
      <td>{debate.usage.rounds} / {debate.limits.max_rounds}</td>
      <td>{debate.final_score === null ? "-" : debate.final_score.toFixed(2)}</td>
      <td>{new Date(debate.created_at).toLocaleTimeString()}</td>
    </tr>)}</tbody></table>;
}

