import { useEffect, useState } from "react";
import { api } from "../api";

const SYSTEMS = [
  ["memorymesh", "MemoryMesh"],
  ["latest_wins", "Latest-wins store"],
  ["append_only", "Plain vector RAG"],
];
const METRICS = [
  ["current", "Right answer today", "The values the system would answer with are exactly the correct ones."],
  ["time_travel", "Right answer for a past date", "Neither baseline keeps track of when facts were true."],
  ["clean_context", "Nothing outdated handed to the LLM", "Share of questions where no stale or wrong value reaches the model."],
];

export default function Bench() {
  const [res, setRes] = useState(null);
  const [state, setState] = useState("loading");
  const [err, setErr] = useState("");

  useEffect(() => {
    api.benchmark().then((r) => { setRes(r); setState("ready"); }).catch(() => setState("none"));
  }, []);

  const runIt = async () => {
    setState("running");
    setErr("");
    try {
      setRes(await api.runBenchmark());
      setState("ready");
    } catch (e) {
      setErr(e.message);
      setState(res ? "ready" : "none");
    }
  };

  if (state === "loading") return <p className="muted">Loading…</p>;
  if (state === "none" || state === "running")
    return (
      <div className="bench">
        <p className="empty">
          No results yet. The benchmark replays generated conflicts of ten kinds through MemoryMesh and two common baselines.
        </p>
        <button className="btn primary" onClick={runIt} disabled={state === "running"}>
          {state === "running" ? "Running, about a minute…" : "Run benchmark"}
        </button>
        {err && <p className="error">{err}</p>}
      </div>
    );

  const o = res.overall;
  return (
    <div className="bench">
      <p className="muted small">
        {o.cases} generated cases, {res.mode === "text" ? "read as plain text by the LLM" : "given as structured facts"}. Models: {res.models.embedder}, {res.models.nli}
        {res.models.llm ? `, ${res.models.llm}` : ""}.
      </p>
      {METRICS.map(([k, label, hint]) => (
        <section key={k} className="metric">
          <h3>{label}</h3>
          <p className="muted small">{hint}</p>
          {SYSTEMS.map(([s, name]) => {
            const v = o[s][k];
            return (
              <div key={s} className={`bar-row ${s}`}>
                <span className="bar-name">{name}</span>
                <span className="bar-track">
                  <span className="bar-fill" style={{ width: `${v ?? 0}%` }} />
                </span>
                <span className="bar-val">{v === null ? "n/a" : `${Math.round(v)}%`}</span>
              </div>
            );
          })}
        </section>
      ))}
      <section className="metric">
        <h3>MemoryMesh chose the expected action</h3>
        <p className="big-num">{Math.round(o.memorymesh.decision)}%</p>
      </section>

      <h3>By kind of conflict</h3>
      <table className="bench-table">
        <thead>
          <tr>
            <th>Conflict</th>
            <th>MemoryMesh</th>
            <th>Latest-wins</th>
            <th>Plain RAG</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(res.categories).map(([k, c]) => (
            <tr key={k}>
              <td>{c.label}</td>
              <td>{Math.round(c.memorymesh.current)}%</td>
              <td>{Math.round(c.latest_wins.current)}%</td>
              <td>{Math.round(c.append_only.current)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">{res.note}</p>
      <button className="btn ghost" onClick={runIt}>
        Run again
      </button>
    </div>
  );
}
