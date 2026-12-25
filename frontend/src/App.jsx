import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import Ask from "./components/Ask";
import Bench from "./components/Bench";
import Feed from "./components/Feed";
import Graph from "./components/Graph";
import Inspect from "./components/Inspect";
import Review from "./components/Review";
import TimelineScreen from "./components/TimelineScreen";

const EMPTY_GRAPH = { nodes: [], links: [] };

export default function App() {
  const [health, setHealth] = useState(null);
  const [demo, setDemo] = useState(null);
  const [decisions, setDecisions] = useState([]);
  const [memories, setMemories] = useState([]);
  const [graph, setGraph] = useState(EMPTY_GRAPH);
  const [review, setReview] = useState({ disputed: [], needs_review: [] });
  const [sources, setSources] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [cursor, setCursor] = useState(null);
  const [knownMode, setKnownMode] = useState(false);
  const [selectedId, setSelectedId] = useState(null);
  const [screen, setScreen] = useState("feed");
  const [version, setVersion] = useState(0);

  const refresh = useCallback(async () => {
    const [d, dec, mem, g, r, s] = await Promise.all([api.demo(), api.decisions(), api.memories(), api.graph(), api.review(), api.sources()]);
    setDemo(d);
    setDecisions(dec);
    setMemories(mem);
    setGraph(g);
    setReview(r);
    setSources(s);
    setVersion((v) => v + 1);
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ ok: false }));
    refresh().catch(() => setError("Can’t reach the backend. Start it with: python -m uvicorn app.main:app --reload"));
  }, [refresh]);

  const run = useCallback(
    async (fn, kind) => {
      setBusy(true);
      setError("");
      try {
        await fn();
        await refresh();
        if (kind === "reset") {
          setSelectedId(null);
          setCursor(null);
          setKnownMode(false);
        }
        return true;
      } catch (e) {
        setError(e.message);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [refresh],
  );

  const memById = useMemo(() => new Map(memories.map((m) => [m.id, m])), [memories]);
  const counts = useMemo(() => {
    const c = { active: 0, historical: 0, rejected: 0, disputed: 0, review: 0 };
    for (const m of memories) {
      c[m.status] = (c[m.status] || 0) + 1;
      if (m.needs_review) c.review++;
    }
    return c;
  }, [memories]);
  const inbox = review.disputed.length + review.needs_review.length;

  const SCREENS = [
    ["feed", "Live feed"],
    ["timeline", "Timeline"],
    ["ask", "Ask"],
    ["review", inbox ? `Review (${inbox})` : "Review"],
    ["graph", "Graph"],
    ["bench", "Benchmark"],
  ];

  return (
    <div className="app">
      <header className="top">
        <div className="brand">
          <h1>MemoryMesh</h1>
          <p>Long-term memory for AI that decides what is still true, and shows why.</p>
        </div>
        <dl className="stats" aria-label="What is in memory">
          <div><dt><i className="sw s-active" />True now</dt><dd>{counts.active}</dd></div>
          <div><dt><i className="sw s-historical" />History</dt><dd>{counts.historical}</dd></div>
          <div><dt><i className="sw s-rejected" />Rejected</dt><dd>{counts.rejected}</dd></div>
          <div><dt><i className="sw s-disputed" />Disputed</dt><dd>{counts.disputed}</dd></div>
          <div><dt><i className="sw review-sw" />To check</dt><dd>{counts.review}</dd></div>
        </dl>
        <p className={`health ${health?.llm ? "ok" : "off"}`}>
          {health === null ? "Connecting…" : health.ok === false ? "Backend offline" : health.llm ? "LLM connected" : "No LLM key"}
        </p>
      </header>

      <nav className="mainnav" aria-label="Screens">
        {SCREENS.map(([k, label]) => (
          <button key={k} aria-current={screen === k ? "page" : undefined} className={k === "review" && inbox ? "has-items" : ""} onClick={() => setScreen(k)}>
            {label}
          </button>
        ))}
      </nav>

      {error && (
        <div className="error-bar" role="alert">
          <span>{error}</span>
          <button className="linkish" onClick={() => setError("")}>Dismiss</button>
        </div>
      )}

      <main className={`screen screen-${screen}`}>
        {screen === "feed" && (
          <Feed demo={demo} decisions={decisions} memories={memories} memById={memById} busy={busy} run={run} onSelect={setSelectedId} llm={!!health?.llm} />
        )}
        {screen === "timeline" && (
          <TimelineScreen
            memories={memories}
            cursor={cursor}
            knownMode={knownMode}
            setKnownMode={setKnownMode}
            onCursor={setCursor}
            onSelect={setSelectedId}
            selectedId={selectedId}
          />
        )}
        {screen === "ask" && <Ask questions={demo?.questions} cursor={cursor} knownMode={knownMode} onSelect={setSelectedId} onCursor={setCursor} />}
        {screen === "review" && (
          <div className="narrow">
            <h2 className="display">Review inbox</h2>
            <p className="muted lede">
              MemoryMesh settles most conflicts on its own. These are the ones it refused to guess on, plus facts whose foundation
              changed.
            </p>
            <Review review={review} busy={busy} run={run} onSelect={setSelectedId} />
          </div>
        )}
        {screen === "graph" && (
          <Graph graph={graph} memoriesById={memById} cursor={cursor} knownMode={knownMode} onSelect={setSelectedId} selectedId={selectedId} onCursor={setCursor} />
        )}
        {screen === "bench" && (
          <div className="narrow">
            <h2 className="display">Benchmark</h2>
            <p className="muted lede">The same conflicts, handled by MemoryMesh and by two common ways of storing AI memory.</p>
            <Bench />
          </div>
        )}
      </main>

      {selectedId && (
        <aside className="drawer" aria-label="Fact details">
          <div className="drawer-head">
            <h2>Fact details</h2>
            <button className="btn ghost" onClick={() => setSelectedId(null)}>Close</button>
          </div>
          <div className="drawer-body">
            <Inspect id={selectedId} version={version} sources={sources} onSelect={setSelectedId} />
          </div>
        </aside>
      )}
    </div>
  );
}
