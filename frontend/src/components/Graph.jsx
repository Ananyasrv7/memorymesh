import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import { forceCollide, forceX, forceY } from "d3-force";
import { visible } from "../time";

const C = {
  ink: "#18212B",
  line: "#C9D1D8",
  active: "#0E7C66",
  historical: "#7C8794",
  rejected: "#B4432F",
  disputed: "#C7860C",
  review: "#5B45B0",
  surface: "#F6F8F9",
};
const EDGE = {
  supersedes: { color: "#7C8794", dash: null, label: "replaced" },
  refines: { color: "#0E7C66", dash: [3, 2], label: "refined" },
  coexists_with: { color: "#9AA5B1", dash: [2, 3], label: "coexists" },
  contradicts: { color: "#B4432F", dash: null, label: "contradicts" },
  depends_on: { color: "#5B45B0", dash: null, label: "depends on" },
};

export default function Graph({ graph, memoriesById, cursor, knownMode, onSelect, selectedId, onCursor }) {
  const wrap = useRef(null);
  const fg = useRef(null);
  const [size, setSize] = useState({ w: 600, h: 300 });
  const positions = useRef(new Map());

  useLayoutEffect(() => {
    const el = wrap.current;
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Keep node positions between refreshes so the graph doesn't jump every time a fact arrives
  const data = useMemo(() => {
    const nodes = graph.nodes.map((n) => {
      const prev = positions.current.get(n.id);
      return prev ? { ...n, x: prev.x, y: prev.y, vx: 0, vy: 0 } : { ...n };
    });
    const links = graph.links.map((l) => ({ ...l }));
    return { nodes, links };
  }, [graph]);

  useEffect(() => {
    const t = setInterval(() => {
      for (const n of data.nodes) if (n.x !== undefined) positions.current.set(n.id, { x: n.x, y: n.y });
    }, 500);
    return () => clearInterval(t);
  }, [data]);

  useEffect(() => {
    if (!fg.current) return;
    // The panel is wide and short, so pull nodes harder vertically than horizontally
    fg.current.d3Force("charge").strength(-110).distanceMax(260);
    fg.current.d3Force("link").distance((l) => (EDGE[l.type] ? 44 : 34)).strength((l) => (EDGE[l.type] ? 0.2 : 0.8));
    fg.current.d3Force("collide", forceCollide((n) => (n.kind === "subject" ? 30 : 20)).strength(0.9));
    fg.current.d3Force("x", forceX(0).strength(0.015));
    fg.current.d3Force("y", forceY(0).strength(0.12));
    fg.current.d3ReheatSimulation();
  }, [data]);

  const knownAt = knownMode && cursor ? cursor : null;
  const isLit = (n) => {
    const m = memoriesById.get(n.memory_id);
    return m ? visible(m, cursor, knownAt) : false;
  };
  const learned = (n) => {
    if (!knownAt) return true;
    const m = memoriesById.get(n.memory_id);
    return m ? new Date(m.recorded_at) <= knownAt : true;
  };

  const drawNode = (n, ctx, scale) => {
    if (n.kind === "subject") {
      const fs = 12 / scale;
      ctx.font = `600 ${fs}px "Instrument Sans Variable", sans-serif`;
      const w = ctx.measureText(n.label).width;
      ctx.fillStyle = C.ink;
      ctx.beginPath();
      ctx.roundRect(n.x - w / 2 - 6 / scale, n.y - fs * 0.85, w + 12 / scale, fs * 1.7, 4 / scale);
      ctx.fill();
      ctx.fillStyle = C.surface;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(n.label, n.x, n.y + 0.5 / scale);
      return;
    }
    if (!learned(n)) return;
    const lit = isLit(n);
    const r = (n.status === "active" ? 6 : 5) / Math.sqrt(scale) + 1.5;
    ctx.globalAlpha = lit ? 1 : 0.32;
    ctx.fillStyle = C[n.status] || C.historical;
    ctx.beginPath();
    ctx.arc(n.x, n.y, r, 0, 2 * Math.PI);
    ctx.fill();
    if (n.status === "rejected") {
      ctx.strokeStyle = C.surface;
      ctx.lineWidth = 1.4 / scale;
      ctx.beginPath();
      ctx.moveTo(n.x - r * 0.5, n.y - r * 0.5);
      ctx.lineTo(n.x + r * 0.5, n.y + r * 0.5);
      ctx.moveTo(n.x + r * 0.5, n.y - r * 0.5);
      ctx.lineTo(n.x - r * 0.5, n.y + r * 0.5);
      ctx.stroke();
    }
    if (n.needs_review && !knownAt) {
      ctx.strokeStyle = C.review;
      ctx.lineWidth = 2 / scale;
      ctx.beginPath();
      ctx.arc(n.x, n.y, r + 3 / scale, 0, 2 * Math.PI);
      ctx.stroke();
    }
    if (n.memory_id === selectedId) {
      ctx.strokeStyle = C.ink;
      ctx.lineWidth = 1.5 / scale;
      ctx.beginPath();
      ctx.arc(n.x, n.y, r + 5.5 / scale, 0, 2 * Math.PI);
      ctx.stroke();
    }
    const fs = 10.5 / scale;
    ctx.font = `${n.status === "active" ? 600 : 450} ${fs}px "Instrument Sans Variable", sans-serif`;
    ctx.fillStyle = n.status === "rejected" ? C.rejected : C.ink;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    const label = n.label.length > 22 ? n.label.slice(0, 21) + "…" : n.label;
    ctx.fillText(label, n.x, n.y + r + 2 / scale);
    if (n.status === "rejected") {
      const w = ctx.measureText(label).width;
      ctx.strokeStyle = C.rejected;
      ctx.lineWidth = 1 / scale;
      ctx.beginPath();
      ctx.moveTo(n.x - w / 2, n.y + r + 2 / scale + fs * 0.55);
      ctx.lineTo(n.x + w / 2, n.y + r + 2 / scale + fs * 0.55);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  };

  const pointerArea = (n, color, ctx) => {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(n.x, n.y, n.kind === "subject" ? 14 : 9, 0, 2 * Math.PI);
    ctx.fill();
  };

  return (
    <section className="graph" aria-label="Memory graph">
      <header className="panel-head">
        <div>
          <h2>Memory graph</h2>
          <p className="muted">
            Dark labels are the things Acme runs; dots are facts about them, coloured like the timeline. Lines show how facts relate.
            Click a dot for its full story.
          </p>
        </div>
        {cursor && (
          <div className="time-note">
            <span>
              Showing <strong>{cursor.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}</strong>. Faded facts weren’t true then.
            </span>
            <button className="btn" onClick={() => onCursor(null)}>Back to today</button>
          </div>
        )}
      </header>
      <div className="graph-canvas" ref={wrap}>
        {graph.nodes.length === 0 ? (
          <p className="empty">The graph fills in as facts arrive.</p>
        ) : (
          <ForceGraph2D
            ref={fg}
            graphData={data}
            width={size.w}
            height={size.h}
            backgroundColor="rgba(0,0,0,0)"
            nodeId="id"
            nodeCanvasObject={drawNode}
            nodePointerAreaPaint={pointerArea}
            nodeLabel={(n) => (n.kind === "memory" ? `${n.statement}\n${n.source}` : n.label)}
            linkColor={(l) => (EDGE[l.type] ? EDGE[l.type].color : C.line)}
            linkWidth={(l) => (EDGE[l.type] ? 1.4 : 0.8)}
            linkLineDash={(l) => (EDGE[l.type] ? EDGE[l.type].dash : null)}
            linkDirectionalArrowLength={(l) => (l.type === "supersedes" || l.type === "depends_on" || l.type === "refines" ? 4 : 0)}
            linkDirectionalArrowRelPos={0.92}
            linkLabel={(l) => (EDGE[l.type] ? `${EDGE[l.type].label}${l.reason ? `: ${l.reason}` : ""}` : l.type.replaceAll("_", " "))}
            onNodeClick={(n) => n.kind === "memory" && onSelect(n.memory_id)}
            cooldownTicks={120}
            d3VelocityDecay={0.35}
            onEngineStop={() => fg.current?.zoomToFit(500, 80)}
          />
        )}
      </div>
      <footer className="graph-foot legend">
        {Object.entries(EDGE).map(([k, v]) => (
          <span key={k} className="edge-key">
            <i style={{ background: v.color }} /> {v.label}
          </span>
        ))}
      </footer>
    </section>
  );
}
