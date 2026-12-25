import { fmtDate, visible } from "../time";
import Lanes from "./Lanes";

// Plain-language read-out of what MemoryMesh believes at the cursor
function SaysList({ memories, cursor, knownMode, onSelect }) {
  const knownAt = knownMode && cursor ? cursor : null;
  const vis = memories.filter((m) => visible(m, cursor, knownAt));
  const bySubject = new Map();
  for (const m of vis) {
    const ctx = Object.values(m.context || {}).join(", ");
    const key = `${m.predicate}|${ctx}`;
    if (!bySubject.has(m.subject)) bySubject.set(m.subject, new Map());
    const preds = bySubject.get(m.subject);
    if (!preds.has(key)) preds.set(key, { predicate: m.predicate, ctx, items: [] });
    preds.get(key).items.push(m);
  }
  const subjects = [...bySubject.keys()].sort();

  return (
    <aside className="says">
      <h2>{cursor ? `On ${fmtDate(cursor)}` : "Today"}, MemoryMesh would say</h2>
      <p className="muted small">
        {knownMode && cursor
          ? "Using only what it had been told by that date."
          : "Using everything it knows now, applied to that date."}
      </p>
      {subjects.length === 0 && <p className="muted">Nothing was known yet.</p>}
      {subjects.map((s) => (
        <section key={s}>
          <h3>{s}</h3>
          <ul>
            {[...bySubject.get(s).values()]
              .sort((a, b) => a.predicate.localeCompare(b.predicate))
              .map((p) => {
                const disputed = p.items.some((m) => m.status === "disputed");
                const review = p.items.some((m) => m.needs_review && !knownMode);
                return (
                  <li key={p.predicate + p.ctx}>
                    <span className="says-pred">
                      {p.predicate.replaceAll("_", " ")}
                      {p.ctx && ` (${p.ctx})`}
                    </span>
                    <span className="says-val">
                      {disputed && <span className="says-flag disputed">Not sure: </span>}
                      {p.items.map((m, i) => (
                        <span key={m.id}>
                          {i > 0 && (disputed ? " or " : ", ")}
                          <button className="linkish" onClick={() => onSelect(m.id)}>{m.object}</button>
                        </span>
                      ))}
                      {review && <span className="says-flag review"> needs checking</span>}
                    </span>
                  </li>
                );
              })}
          </ul>
        </section>
      ))}
    </aside>
  );
}

export default function TimelineScreen(props) {
  return (
    <div className="timeline-screen">
      <Lanes {...props} />
      <SaysList memories={props.memories} cursor={props.cursor} knownMode={props.knownMode} onSelect={props.onSelect} />
    </div>
  );
}
