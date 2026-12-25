import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtShort } from "../time";
import { ActionBadge, StatusBadge } from "./Badge";

const EDGE_WORDS = {
  supersedes: ["replaced", "was replaced by"],
  refines: ["refined", "was refined by"],
  coexists_with: ["coexists with", "coexists with"],
  contradicts: ["contradicts", "is contradicted by"],
  depends_on: ["depends on", "is needed by"],
};

export default function Inspect({ id, version, sources, onSelect }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!id) return;
    setErr("");
    api.memory(id).then(setData).catch((e) => setErr(e.message));
  }, [id, version]);

  if (!id) return <p className="empty">Click any bar in the timeline or dot in the graph to see where a fact came from and every decision that touched it.</p>;
  if (err) return <p className="error">{err}</p>;
  if (!data || data.memory.id !== id) return <p className="muted">Loading…</p>;

  const m = data.memory;
  const srcName = (sid) => sources.find((s) => s.id === sid)?.name || `source ${sid}`;

  return (
    <div className="inspect">
      <p className="inspect-statement">{m.statement}</p>
      <StatusBadge memory={m} />
      <dl className="facts">
        <dt>True</dt>
        <dd>
          {fmtShort(m.valid_from)} to {m.valid_to ? fmtShort(m.valid_to) : "now"}
        </dd>
        <dt>Learned</dt>
        <dd>{fmtShort(m.recorded_at)}</dd>
        <dt>Source</dt>
        <dd>
          {m.source.name}, trust {m.source.trust.toFixed(2)}
        </dd>
        {m.corroborating_source_ids.length > 0 && (
          <>
            <dt>Also seen in</dt>
            <dd>{m.corroborating_source_ids.map(srcName).join(", ")}</dd>
          </>
        )}
        <dt>Confidence</dt>
        <dd>
          <span className="meter" aria-hidden="true">
            <span style={{ width: `${m.confidence * 100}%` }} />
          </span>{" "}
          {(m.confidence * 100).toFixed(0)}%
        </dd>
        {Object.keys(m.context || {}).length > 0 && (
          <>
            <dt>Applies to</dt>
            <dd>{Object.entries(m.context).map(([k, v]) => `${k}: ${v}`).join(", ")}</dd>
          </>
        )}
      </dl>
      {m.review_reason && <p className="note review-note">{m.review_reason}</p>}

      <h3>Decisions</h3>
      <ol className="mini-decisions">
        {data.decisions.map((d) => (
          <li key={d.id}>
            <ActionBadge action={d.action} /> <span className="muted small">{fmtShort(d.at)}</span>
            <p>{d.explanation}</p>
          </li>
        ))}
      </ol>

      {data.edges.length > 0 && (
        <>
          <h3>Links</h3>
          <ul className="links">
            {data.edges.map((e) => {
              const out = e.src_id === m.id;
              const other = out ? e.dst_id : e.src_id;
              const words = EDGE_WORDS[e.type] || [e.type, e.type];
              return (
                <li key={e.id}>
                  This {out ? words[0] : words[1]}{" "}
                  <button className="linkish" onClick={() => onSelect(other)}>
                    M{other}
                  </button>
                  {e.reason && <span className="muted small"> ({e.reason})</span>}
                </li>
              );
            })}
          </ul>
        </>
      )}

      <h3>Every version of this fact</h3>
      <ol className="versions">
        {data.history.map((v) => (
          <li key={v.id} className={v.id === m.id ? "here" : ""}>
            <button className="linkish" onClick={() => onSelect(v.id)}>
              {v.object}
            </button>
            <StatusBadge memory={v} />
            <span className="muted small">
              {v.status === "rejected"
                ? `claimed for ${fmtShort(v.valid_from)}, never accepted`
                : `${fmtShort(v.valid_from)} to ${v.valid_to ? fmtShort(v.valid_to) : "now"}`}
              , {v.source.name}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
