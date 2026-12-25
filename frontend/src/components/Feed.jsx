import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { ActionBadge } from "./Badge";
import DecisionCard, { MEANINGS } from "./DecisionCard";

const PRESET_SOURCES = [
  { name: "#infra Slack", kind: "chat", trust: 0.7 },
  { name: "Ops Tickets", kind: "ticket", trust: 0.75 },
  { name: "Infra Wiki", kind: "wiki", trust: 0.9 },
  { name: "Deploy Bot", kind: "system", trust: 0.95 },
  { name: "Intern scratch notes", kind: "note", trust: 0.3 },
];

export default function Feed({ demo, decisions, memories, memById, busy, run, onSelect, llm }) {
  const [focus, setFocus] = useState(null);
  const listRef = useRef(null);
  const sorted = useMemo(() => [...decisions].sort((a, b) => a.seq - b.seq), [decisions]);
  useEffect(() => setFocus(null), [decisions.length]); // a new decision always takes the stage

  const byStep = new Map();
  const extra = [];
  for (const d of sorted) {
    const step = d.input?.demo_step;
    if (step) byStep.set(step, [...(byStep.get(step) || []), d]);
    else extra.push(d);
  }
  const next = demo?.next_step;
  const total = demo?.events.length || 0;
  const finished = next > total;
  const shown = focus ? sorted.find((d) => d.id === focus) : sorted[sorted.length - 1];
  const nextEv = demo?.events.find((e) => e.step === next);

  useEffect(() => {
    const el = listRef.current?.querySelector(".qitem.active") || listRef.current?.querySelector(".qitem.next");
    el?.scrollIntoView({ block: "nearest" });
  }, [shown?.id, next]);

  return (
    <div className="feed">
      <aside className="queue" aria-label="Incoming facts">
        <div className="queue-head">
          <h2>Incoming facts</h2>
          <p className="muted small">Acme’s wiki, Slack, tickets and bots, in the order they arrive.</p>
          <div className="queue-actions">
            <button className="btn primary" disabled={busy || finished || (nextEv?.requires_llm && !llm)} onClick={() => run(api.step)}>
              {finished ? "All facts played" : `Play fact ${next} of ${total}`}
            </button>
            <button className="btn" disabled={busy || finished} onClick={() => run(api.runAll)}>
              Play all
            </button>
            <button
              className="btn ghost"
              disabled={busy}
              onClick={() => window.confirm("Clear all memories and start the demo again?") && run(api.reset, "reset")}
            >
              Start over
            </button>
          </div>
        </div>
        <ol className="queue-list" ref={listRef}>
          {demo?.events.map((ev) => {
            const decs = byStep.get(ev.step) || [];
            const isNext = ev.step === next;
            const active = shown && decs.some((d) => d.id === shown.id);
            return (
              <li key={ev.step}>
                <button
                  className={`qitem ${decs.length ? "done" : ""} ${isNext ? "next" : ""} ${active ? "active" : ""}`}
                  disabled={!decs.length}
                  onClick={() => setFocus(decs[decs.length - 1].id)}
                >
                  <span className="qn">{ev.step}</span>
                  <span className="qtext">
                    <span className="qtitle">{ev.title}</span>
                    <span className="qsrc">
                      {(ev.fact || ev.text).source}, trust {(ev.fact || ev.text).trust.toFixed(2)}
                    </span>
                  </span>
                  {decs[0] ? <ActionBadge action={decs[0].action} /> : isNext ? <span className="qnext">Next</span> : null}
                </button>
              </li>
            );
          })}
          {extra.map((d) => (
            <li key={d.id}>
              <button className={`qitem done ${shown?.id === d.id ? "active" : ""}`} onClick={() => setFocus(d.id)}>
                <span className="qn">+</span>
                <span className="qtext">
                  <span className="qtitle">{d.action.startsWith("REVIEW") ? "Review decision" : d.input?.statement || "Your fact"}</span>
                  <span className="qsrc">{d.input?.source || "Review inbox"}</span>
                </span>
                <ActionBadge action={d.action} />
              </button>
            </li>
          ))}
        </ol>
        <Composer busy={busy} run={run} llm={llm} />
      </aside>

      <section className="stage" aria-live="polite">
        {shown ? (
          <DecisionCard key={shown.id} decision={shown} memById={memById} memories={memories} onSelect={onSelect} />
        ) : (
          <Welcome next={nextEv} />
        )}
      </section>
    </div>
  );
}

function Welcome({ next }) {
  return (
    <div className="welcome">
      <h2 className="display">Watch an AI’s memory decide what’s true</h2>
      <p>
        Acme’s AI assistant learns about its servers from a wiki, Slack, tickets and bots. Some of those sources are out of
        date, some are wrong, and some disagree with each other. A normal AI memory stores all of it and gets confused.
      </p>
      <p>
        Press <strong>Play fact 1</strong> to send the first fact in{next ? ` (“${next.title}”)` : ""}. For every fact,
        MemoryMesh picks one of these and explains why:
      </p>
      <dl className="meanings">
        {MEANINGS.map(([a, text]) => (
          <div key={a}>
            <dt><ActionBadge action={a} /></dt>
            <dd>{text}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function Composer({ busy, run, llm }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [src, setSrc] = useState(0);
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const s = PRESET_SOURCES[src];
  const submit = (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    run(() => api.ingestText({ text, source: s.name, source_kind: s.kind, trust: s.trust, observed_at: `${date}T12:00:00Z` })).then(
      (ok) => ok && setText(""),
    );
  };
  if (!open)
    return (
      <div className="composer closed">
        <button className="btn" onClick={() => setOpen(true)} disabled={!llm} title={llm ? "" : "Needs an LLM key in backend/.env"}>
          Type your own fact
        </button>
      </div>
    );
  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="composer-text">Tell MemoryMesh something new, in plain words</label>
      <textarea
        id="composer-text"
        rows={3}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. FYI, api-prod moved to Python 3.13 this morning."
        autoFocus
      />
      <div className="composer-row">
        <select value={src} onChange={(e) => setSrc(Number(e.target.value))} aria-label="Who is saying this">
          {PRESET_SOURCES.map((p, i) => (
            <option key={p.name} value={i}>
              {p.name} (trust {p.trust.toFixed(2)})
            </option>
          ))}
        </select>
        <input type="date" value={date} onChange={(e) => setDate(e.target.value)} aria-label="Date received" />
      </div>
      <div className="composer-row">
        <button className="btn primary" disabled={busy || !text.trim()}>
          {busy ? "Reading…" : "Add to memory"}
        </button>
        <button type="button" className="btn ghost" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}
