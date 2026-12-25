import { useState } from "react";
import { fmtShort, makeScale, toDate } from "../time";
import { ActionBadge } from "./Badge";

const words = (p) => p.replaceAll("_", " ");
const slotName = (m) => `${m.subject}’s ${words(m.predicate)}`;
const pct = (x) => `${Math.round(x * 100)}%`;
const trust = (m) => m.source.trust.toFixed(2);

export const MEANINGS = [
  ["ADD", "First time it hears about something."],
  ["CORROBORATE", "Another source confirms what it already knows."],
  ["REPLACE", "Newer or more trusted information takes over. The old value is kept as history."],
  ["MODIFY", "The new value adds detail to the old one instead of contradicting it."],
  ["COEXIST", "Both are true: a different scope, several values at once, or a different time."],
  ["REJECT", "An unreliable source contradicts a trusted fact. Kept on record, never used."],
  ["DISPUTE", "Equally trusted sources disagree, so a person decides."],
];

function headline(d, mem, targets) {
  const r = d.scores?.reason;
  switch (d.action) {
    case "ADD": return `Stored a new fact about ${mem.subject}`;
    case "CORROBORATE": return "Confirmed something it already knew";
    case "REPLACE": return `Updated ${slotName(mem)}`;
    case "MODIFY": return `Refined ${slotName(mem)}`;
    case "COEXIST":
      if (r === "temporal") return "Filed an old record as history";
      if (r === "context") return "Kept both, because they apply to different things";
      return `Added another value to ${slotName(mem)}`;
    case "REJECT": return "Ignored an unreliable claim";
    case "DISPUTE": return "Found a conflict it shouldn’t guess on";
    default: return targets.length ? "A reviewer settled it" : "Reviewed";
  }
}

function why(d, mem, targets, memById) {
  const old = targets[0];
  const inp = d.input || {};
  const out = [];
  switch (d.action) {
    case "ADD":
      out.push(`This is the first time MemoryMesh has heard about ${slotName(mem)}.`);
      break;
    case "CORROBORATE":
      out.push(
        `${inp.source || "A second source"} says the same thing as ${mem.source.name}. Instead of storing a duplicate, MemoryMesh counts it as extra evidence.`,
      );
      if (d.scores?.confidence_before !== undefined)
        out.push(`Confidence went from ${pct(d.scores.confidence_before)} to ${pct(d.scores.confidence_after)}.`);
      break;
    case "REPLACE":
      if (old && old.status === "rejected")
        out.push(`Both claims are about the same time, but ${mem.source.name} is more trusted than ${old.source.name} (${trust(mem)} vs ${trust(old)}), so its value wins.`);
      else if (old)
        out.push(
          `The new fact is about ${fmtShort(mem.valid_from)}, later than the old one (${fmtShort(old.valid_from)}). So the world changed: “${old.object}” was true until ${fmtShort(old.valid_to)} and stays in history, and “${mem.object}” is the answer from now on.`,
        );
      break;
    case "MODIFY":
      out.push(`“${mem.object}” keeps everything in “${old?.object}” and adds detail, so this is a refinement, not a contradiction. The old version stays in history.`);
      break;
    case "COEXIST": {
      const r = d.scores?.reason;
      if (r === "temporal")
        out.push(`This record describes ${fmtShort(mem.valid_from)} to ${fmtShort(mem.valid_to)}, before “${old?.object}” became true. It was correct back then, so it is filed as history. It arrived late, but it is old news, so it does not change today’s answer. A normal memory would have let it overwrite the newer value.`);
      else if (r === "context") {
        const key = Object.keys(mem.context || {})[0] || "scope";
        out.push(`Both are about ${words(mem.predicate)}, but for a different ${key}: ${[mem, ...targets].map((m) => `${Object.values(m.context || {}).join(", ") || "general"} → ${m.object}`).join(", ")}. Both are true at once.`);
      } else
        out.push(`${mem.subject} can have several ${words(mem.predicate)} values at the same time, so “${mem.object}” is added next to ${targets.map((t) => `“${t.object}”`).join(", ")}.`);
      break;
    }
    case "REJECT":
      out.push(`${mem.source.name} is a low-trust source (${trust(mem)}) and contradicts ${old?.source.name} (${old ? trust(old) : "?"}). MemoryMesh keeps the claim on record but never uses it to answer.`);
      break;
    case "DISPUTE":
      out.push(`${old?.source.name} and ${mem.source.name} are about equally trusted (${old ? trust(old) : "?"} vs ${trust(mem)}) and describe the same time. Rather than guessing, MemoryMesh asks a person. It’s waiting in the Review tab.`);
      break;
    default:
      out.push(d.explanation);
  }
  const deps = (d.scores?.depends_on || []).map((i) => memById.get(i)).filter(Boolean);
  if (deps.length) out.push(`It relies on “${deps[0].statement.replace(/\.$/, "")}”. If that changes, this fact gets flagged for review.`);
  return out;
}

function Value({ m, onSelect, strike, label }) {
  if (!m) return null;
  return (
    <div className="value">
      {label && <span className="value-label">{label}</span>}
      <button className={`value-chip s-${m.status} ${strike ? "strike" : ""}`} onClick={() => onSelect(m.id)}>
        {m.object}
      </button>
      <span className="value-src">
        {m.source.name}, trust {trust(m)}
      </span>
    </div>
  );
}

function Change({ d, mem, targets, onSelect, memories }) {
  const old = targets[0];
  const r = d.scores?.reason;
  const Arrow = () => <span className="change-arrow" aria-hidden="true">→</span>;
  switch (d.action) {
    case "REPLACE":
    case "MODIFY":
      return (
        <div className="change">
          <Value m={old} label="Before" onSelect={onSelect} strike={old?.status === "rejected"} />
          <Arrow />
          <Value m={mem} label="Now" onSelect={onSelect} />
        </div>
      );
    case "REJECT":
      return (
        <div className="change">
          <Value m={old} label="Still true" onSelect={onSelect} />
          <span className="change-vs">kept over</span>
          <Value m={mem} label="Ignored" onSelect={onSelect} strike />
        </div>
      );
    case "DISPUTE":
      return (
        <div className="change">
          <Value m={old} label="Claim A" onSelect={onSelect} />
          <span className="change-vs">or</span>
          <Value m={mem} label="Claim B" onSelect={onSelect} />
        </div>
      );
    case "COEXIST":
      if (r === "temporal") {
        const current = memories.find((m) => m.subject === mem.subject && m.predicate === mem.predicate && m.status === "active" && !m.valid_to);
        return (
          <div className="change">
            <Value m={mem} label="Filed as history" onSelect={onSelect} />
            <span className="change-vs">today’s answer stays</span>
            <Value m={current || old} label="True now" onSelect={onSelect} />
          </div>
        );
      }
      return (
        <div className="change">
          {[...targets, mem].map((m, i) => (
            <Value key={m.id} m={m} label={i === targets.length ? "New" : "Already known"} onSelect={onSelect} />
          ))}
        </div>
      );
    default:
      return (
        <div className="change">
          <Value m={mem} label={d.action === "CORROBORATE" ? "Confirmed" : "Stored"} onSelect={onSelect} />
        </div>
      );
  }
}

// Every version of this fact on one small chart
function History({ mem, memories, highlight, onSelect }) {
  const versions = memories
    .filter((m) => m.subject === mem.subject && m.predicate === mem.predicate)
    .sort((a, b) => toDate(a.valid_from) - toDate(b.valid_from) || a.id - b.id);
  const now = new Date();
  const min = Math.min(...versions.map((v) => toDate(v.valid_from).getTime()));
  const scale = makeScale(new Date(min - 20 * 86400e3), new Date(now.getTime() + 3600e3), 0.5);
  return (
    <div className="history">
      {versions.map((v) => {
        const start = toDate(v.valid_from);
        const end = v.status === "rejected" ? start : toDate(v.valid_to) || now;
        const left = scale.x(start);
        const w = Math.max(scale.x(end) - left, 0.004);
        const ctx = Object.values(v.context || {}).join(", ");
        return (
          <div key={v.id} className={`history-row ${highlight.has(v.id) ? "hl" : ""}`}>
            <button className="history-label linkish" onClick={() => onSelect(v.id)}>
              <strong>{v.object}</strong> {ctx && <span className="muted">({ctx})</span>}
              <span className="muted"> {v.source.name}</span>
            </button>
            <div className="history-track">
              <span
                className={`hbar s-${v.status} ${v.needs_review ? "review" : ""}`}
                style={{ left: `${left * 100}%`, width: v.status === "rejected" ? undefined : `${w * 100}%` }}
                title={`${fmtShort(v.valid_from)} to ${v.status === "rejected" ? "never accepted" : v.valid_to ? fmtShort(v.valid_to) : "now"}`}
              />
            </div>
            <span className="history-when muted">
              {v.status === "rejected" ? "never accepted" : `${fmtShort(v.valid_from)} to ${v.valid_to ? fmtShort(v.valid_to) : "now"}`}
            </span>
          </div>
        );
      })}
    </div>
  );
}

function Evidence({ d }) {
  const s = d.scores || {};
  const nli = s.nli_new_vs_old;
  return (
    <div className="evidence">
      {nli && (
        <div className="nli">
          <p className="small">How the language model compared the two statements:</p>
          {[
            ["Contradiction", nli.contradiction],
            ["Entailment", nli.entailment],
            ["Unrelated", nli.neutral],
          ].map(([k, v]) => (
            <div key={k} className="bar-row nli-row">
              <span className="bar-name">{k}</span>
              <span className="bar-track"><span className="bar-fill" style={{ width: `${v * 100}%` }} /></span>
              <span className="bar-val">{v.toFixed(2)}</span>
            </div>
          ))}
        </div>
      )}
      <p className="small muted">Engine log: {d.explanation}</p>
    </div>
  );
}

export default function DecisionCard({ decision: d, memById, memories, onSelect }) {
  const [open, setOpen] = useState(false);
  const mem = memById.get(d.memory_id);
  if (!mem) return <p className="muted">{d.explanation}</p>;
  const targets = (d.target_ids || []).map((i) => memById.get(i)).filter(Boolean).filter((t) => t.id !== mem.id);
  const cascade = (d.cascade_ids || []).map((i) => memById.get(i)).filter(Boolean);
  const inp = d.input || {};
  const incoming = inp.statement || mem.statement;

  return (
    <article className="dcard">
      {inp.source && (
        <section className="incoming-fact">
          <p className="from-line muted small">
            From <strong className="ink">{inp.source}</strong> (trust {Number(inp.trust ?? 0.5).toFixed(2)}), received {fmtShort(inp.observed_at)}
          </p>
          <blockquote>{incoming}</blockquote>
        </section>
      )}

      <section className="verdict">
        <ActionBadge action={d.action} big />
        <h2>{headline(d, mem, targets)}</h2>
      </section>

      <Change d={d} mem={mem} targets={targets} onSelect={onSelect} memories={memories} />

      <section className="why">
        <h3>Why</h3>
        {why(d, mem, targets, memById).map((t, i) => (
          <p key={i}>{t}</p>
        ))}
      </section>

      {cascade.length > 0 && (
        <section className="knock">
          <h3>Knock-on effect</h3>
          <p>
            {cascade.length === 1 ? "One fact depended" : `${cascade.length} facts depended`} on the old value, so {cascade.length === 1 ? "it is" : "they are"} now flagged for review:
          </p>
          <ul>
            {cascade.map((c) => (
              <li key={c.id}>
                <button className="linkish" onClick={() => onSelect(c.id)}>{c.statement}</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3>Every version of {slotName(mem)}</h3>
        <History mem={mem} memories={memories} highlight={new Set([mem.id, ...targets.map((t) => t.id)])} onSelect={onSelect} />
      </section>

      <button className="linkish small" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide the evidence" : "Show the evidence"}
      </button>
      {open && <Evidence d={d} />}
    </article>
  );
}
