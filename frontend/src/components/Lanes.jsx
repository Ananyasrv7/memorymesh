import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { believedEnd, fmtDate, makeScale, ticks, toDate, visible } from "../time";

const DAY = 86400e3;
const BAR = 18, GAP = 4, PAD = 8, REJ = 15;

function laneKey(m) {
  const ctx = m.context && Object.keys(m.context).length ? JSON.stringify(m.context) : "";
  return `${m.subject}|${m.predicate}|${ctx}`;
}

function shownStatus(m, knownAt) {
  if (!knownAt) return m.status;
  const sup = toDate(m.superseded_at);
  if (sup && sup > knownAt) return m.status === "disputed" ? "disputed" : "active"; // still believed back then
  return m.status;
}

export default function Lanes({ memories, cursor, knownMode, setKnownMode, onCursor, onSelect, selectedId }) {
  const trackRef = useRef(null);
  const dragging = useRef(false);
  const [width, setWidth] = useState(640);

  const hasTrack = memories.length > 0;
  useLayoutEffect(() => {
    const el = trackRef.current; // the track only exists once there are facts, so re-measure then
    if (!el) return;
    setWidth(el.getBoundingClientRect().width);
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, [hasTrack]);

  const now = useMemo(() => new Date(), [memories]); // eslint-disable-line react-hooks/exhaustive-deps
  const scale = useMemo(() => {
    const starts = memories.map((m) => toDate(m.valid_from).getTime());
    const min = starts.length ? Math.min(...starts) : now.getTime() - 365 * DAY;
    return makeScale(new Date(min - 45 * DAY), new Date(now.getTime() + DAY / 4), 0.35);
  }, [memories, now]);

  const knownAt = knownMode && cursor ? cursor : null;
  const asOf = cursor;

  const lanes = useMemo(() => {
    const map = new Map();
    for (const m of memories) {
      if (knownAt && toDate(m.recorded_at) > knownAt) continue; // not learned yet at that point
      const k = laneKey(m);
      if (!map.has(k)) map.set(k, { key: k, subject: m.subject, predicate: m.predicate, context: m.context, items: [] });
      map.get(k).items.push(m);
    }
    const out = [...map.values()].sort((a, b) => a.subject.localeCompare(b.subject) || a.predicate.localeCompare(b.predicate) || a.key.localeCompare(b.key));
    // Pack overlapping versions (e.g. two disputed claims) onto separate tracks inside the lane
    for (const l of out) {
      const ends = [];
      const sorted = [...l.items].sort((a, b) => toDate(a.valid_from) - toDate(b.valid_from) || a.id - b.id);
      l.track = new Map();
      for (const m of sorted) {
        if (shownStatus(m, knownAt) === "rejected") continue;
        const s0 = toDate(m.valid_from).getTime();
        const e0 = (believedEnd(m, knownAt) || new Date(8.64e15)).getTime();
        let t = ends.findIndex((e) => e <= s0);
        if (t === -1) { t = ends.length; ends.push(e0); } else ends[t] = e0;
        l.track.set(m.id, t);
      }
      l.tracks = Math.max(ends.length, 1);
      l.hasRejected = l.items.some((m) => shownStatus(m, knownAt) === "rejected");
      l.height = PAD * 2 + l.tracks * BAR + (l.tracks - 1) * GAP + (l.hasRejected ? REJ : 0);
    }
    return out;
  }, [memories, knownAt]);

  const tickMarks = useMemo(() => ticks(scale, width), [scale, width]);
  const cursorP = scale.x(cursor || now);

  const setFromX = (clientX) => {
    const r = trackRef.current.getBoundingClientRect();
    const p = (clientX - r.left) / r.width;
    if (p >= scale.x(now) - 0.004) onCursor(null);
    else onCursor(scale.inv(p));
  };
  const down = (e) => {
    if (e.target.closest(".bar")) return; // clicking a bar opens it instead
    dragging.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    setFromX(e.clientX);
  };
  const move = (e) => dragging.current && setFromX(e.clientX);
  const up = () => (dragging.current = false);
  const key = (e) => {
    const step = (e.shiftKey ? 30 : 1) * DAY;
    const base = (cursor || now).getTime();
    if (e.key === "ArrowLeft") onCursor(new Date(base - step));
    else if (e.key === "ArrowRight") onCursor(base + step >= now.getTime() ? null : new Date(base + step));
    else if (e.key === "End") onCursor(null);
    else return;
    e.preventDefault();
  };

  return (
    <section className="lanes" aria-label="Truth over time">
      <header className="panel-head">
        <div>
          <h2>Truth over time</h2>
          <p className="muted">
            Each row is one fact. Green is true now, grey was true before, striped is disputed, a crossed-out diamond was rejected.
            Drag the black line to travel back in time.
          </p>
        </div>
        <div className="lanes-controls">
          <div className="seg" role="group" aria-label="Time travel mode">
            <button aria-pressed={!knownMode} onClick={() => setKnownMode(false)} title="Everything we know now, applied to that date">
              What was really true
            </button>
            <button aria-pressed={knownMode} onClick={() => setKnownMode(true)} title="Only what MemoryMesh had been told by that date">
              What we knew at the time
            </button>
          </div>
          <button className="btn ghost" disabled={!cursor} onClick={() => onCursor(null)}>
            Back to today
          </button>
        </div>
      </header>

      <div className="lanes-scroll">
        {lanes.length === 0 ? (
          <p className="empty">No facts yet. Play the first incoming fact to start the timeline.</p>
        ) : (
          <div className="lanes-grid">
            <div className="lane-labels">
              <div className="lane-flagrow" />
              {lanes.map((l) => (
                <div key={l.key} className="lane-label" style={{ height: l.height }}>
                  <span className="lane-subject">{l.subject}</span>
                  <span className="lane-pred">
                    {l.predicate.replaceAll("_", " ")}
                    {l.context && Object.keys(l.context).length > 0 && <> for {Object.values(l.context).join(", ")}</>}
                  </span>
                </div>
              ))}
              <div className="lane-axisrow" />
            </div>

            <div className="lane-track" ref={trackRef} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
              <div className="lane-flagrow" />
              {lanes.map((l) => (
                <div key={l.key} className="lane-row" style={{ height: l.height }}>
                  {l.items.map((m) => {
                    const st = shownStatus(m, knownAt);
                    const start = toDate(m.valid_from);
                    let end = st === "rejected" ? start : believedEnd(m, knownAt) || now;
                    if (knownAt && end > knownAt) end = knownAt; // nothing is known past the cursor
                    const left = scale.x(start);
                    const w = Math.max(scale.x(end) - left, 0);
                    const px = w * width;
                    const lit = visible(m, asOf, knownAt);
                    const open = !believedEnd(m, knownAt) && st !== "rejected" && !knownAt;
                    const cls = ["bar", `s-${st}`, lit ? "lit" : "", m.needs_review && !knownAt ? "review" : "", open ? "open" : "", selectedId === m.id ? "selected" : ""]
                      .filter(Boolean).join(" ");
                    return (
                      <button
                        key={m.id}
                        className={cls}
                        style={{
                          left: `${left * 100}%`,
                          width: st === "rejected" ? undefined : `${w * 100}%`,
                          top: st === "rejected" ? PAD + l.tracks * (BAR + GAP) - 1 : PAD + (l.track.get(m.id) || 0) * (BAR + GAP),
                        }}
                        onClick={() => onSelect(m.id)}
                        title={`${m.statement}\n${fmtDate(start)} → ${open ? "now" : fmtDate(end)}\nSource: ${m.source.name} (trust ${m.source.trust.toFixed(2)})`}
                        aria-label={`${m.object}, ${st}`}
                      >
                        {(st === "rejected" || px > 46) && <span className="bar-label">{m.object}</span>}
                      </button>
                    );
                  })}
                </div>
              ))}
              <div className="lane-axisrow">
                {tickMarks.map((t) => (
                  <span key={t.d.toISOString()} className={`tick ${t.major ? "major" : ""}`} style={{ left: t.px }}>
                    {t.label}
                  </span>
                ))}
              </div>

              {knownAt && <div className="future" style={{ left: `${cursorP * 100}%` }} aria-hidden="true" />}
              <div className="cursor" style={{ left: `${cursorP * 100}%` }}>
                <div
                  className="cursor-flag"
                  role="slider"
                  tabIndex={0}
                  aria-label="Point in time"
                  aria-valuetext={cursor ? fmtDate(cursor) : "Today"}
                  onKeyDown={key}
                >
                  {cursor ? fmtDate(cursor) : "Today"}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
      <footer className="lanes-foot">
        <span className="legend">
          <i className="sw s-active" /> current <i className="sw s-historical" /> past <i className="sw s-disputed" /> disputed
          <i className="sw s-rejected" /> rejected <i className="sw review-sw" /> needs review
        </span>
        <span className="muted">Recent months are stretched so recent changes stay readable.</span>
      </footer>
    </section>
  );
}
