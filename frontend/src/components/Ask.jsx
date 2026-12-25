import { useState } from "react";
import { api } from "../api";
import { fmtDate, fmtShort } from "../time";
import { Cited, StatusBadge } from "./Badge";

const DEFAULT_PAST = "2026-11-01";

export default function Ask({ questions, cursor, knownMode, onSelect, onCursor }) {
  const [q, setQ] = useState("What Python version does api-prod run?");
  const [ctx, setCtx] = useState({});
  const [res, setRes] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const ask = async (question = q, context = ctx, when = cursor) => {
    if (!question.trim()) return;
    setLoading(true);
    setErr("");
    const base = { question, context };
    if (when) {
      if (knownMode) base.known_at = when.toISOString();
      base.as_of = when.toISOString();
    }
    try {
      const [naive, mesh] = await Promise.all([api.query({ ...base, mode: "naive", top_k: 8 }), api.query({ ...base, mode: "memorymesh" })]);
      setRes({ naive, mesh, question, when });
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  };

  const pick = (p) => {
    setQ(p.q);
    setCtx(p.context || {});
    const when = p.as_of ? new Date(`${p.as_of}T12:00:00Z`) : null;
    onCursor(when);
    ask(p.q, p.context || {}, when);
  };

  const meshIds = res ? new Set(res.mesh.memories.map((m) => m.id)) : new Set();
  const bad = res ? res.naive.memories.filter((m) => !meshIds.has(m.id) && (m.status !== "active" || m.needs_review)) : [];

  return (
    <div className="ask-screen">
      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault();
          ask();
        }}
      >
        <h2 className="display">Ask the same question two ways</h2>
        <p className="muted">
          On the left, a normal AI memory (plain vector RAG) that stores everything it was ever told. On the right, MemoryMesh.
          Same facts, same language model.
        </p>
        <div className="ask-row">
          <input aria-label="Question" value={q} onChange={(e) => { setQ(e.target.value); setCtx({}); }} placeholder="Ask about Acme’s infrastructure" />
          <button className="btn primary" disabled={loading}>{loading ? "Asking…" : "Ask both"}</button>
        </div>
        <div className="when">
          <span>Ask about</span>
          <div className="seg" role="group" aria-label="When">
            <button type="button" aria-pressed={!cursor} onClick={() => onCursor(null)}>Today</button>
            <button type="button" aria-pressed={!!cursor} onClick={() => onCursor(cursor || new Date(`${DEFAULT_PAST}T12:00:00Z`))}>A past date</button>
          </div>
          {cursor && (
            <input
              type="date"
              aria-label="Date"
              value={cursor.toISOString().slice(0, 10)}
              onChange={(e) => e.target.value && onCursor(new Date(`${e.target.value}T12:00:00Z`))}
            />
          )}
          {cursor && knownMode && <span className="muted small">Only using what was known by then (set on the Timeline).</span>}
        </div>
        <div className="chips">
          <span className="muted small">Try:</span>
          {questions?.map((p, i) => (
            <button type="button" key={i} className="chip" onClick={() => pick(p)} title={p.note}>
              {p.q}
              {p.context && ` (${Object.values(p.context).join(", ")})`}
              {p.as_of && ` on ${fmtDate(new Date(`${p.as_of}T12:00:00Z`))}`}
            </button>
          ))}
        </div>
      </form>

      {err && <p className="error">{err}</p>}

      {res && (
        <div className="answers">
          <article className="answer naive">
            <h3>Normal AI memory</h3>
            <p className="answer-text"><Cited text={res.naive.answer} onSelect={onSelect} /></p>
            <p className="small">
              It was handed {res.naive.memories.length} notes with no idea which are current or trustworthy
              {bad.length > 0 && <>, and {bad.length} of them were outdated, rejected or disputed</>}.
            </p>
          </article>
          <article className="answer mesh">
            <h3>MemoryMesh</h3>
            <p className="answer-text"><Cited text={res.mesh.answer} onSelect={onSelect} /></p>
            <p className="small">
              {res.when ? `Answering for ${fmtDate(res.when)}. ` : ""}It only used facts that were true at that time:
            </p>
            <ul className="used">
              {res.mesh.memories.map((m) => (
                <li key={m.id}>
                  <button className="cite" onClick={() => onSelect(m.id)}>M{m.id}</button>
                  <div>
                    <span>{m.statement}</span> <StatusBadge memory={m} />
                    <div className="muted small">{m.source.name}, true from {fmtShort(m.valid_from)}</div>
                  </div>
                </li>
              ))}
            </ul>
            {!res.mesh.used_llm && <p className="muted small">No LLM key, so this answer is a template built from the top memory.</p>}
          </article>
        </div>
      )}
    </div>
  );
}
