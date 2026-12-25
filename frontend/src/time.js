// Shared time helpers. `visible` mirrors backend/app/services/query.py so the UI and the API agree.

export const toDate = (s) => (s ? new Date(s) : null);

export function visible(m, asOf, knownAt) {
  const vf = toDate(m.valid_from);
  const vt = toDate(m.valid_to);
  const rec = toDate(m.recorded_at);
  const sup = toDate(m.superseded_at);
  let effTo;
  if (knownAt) {
    if (rec > knownAt) return false; // not learned yet
    if (m.status === "rejected" && (!sup || sup <= knownAt)) return false;
    effTo = sup && sup <= knownAt ? vt : null;
  } else {
    if (m.status === "rejected") return false;
    effTo = vt;
  }
  const t = asOf || knownAt || new Date();
  return vf <= t && (!effTo || t < effTo);
}

// What the UI should show for a memory when looking back from `knownAt`
export function believedEnd(m, knownAt) {
  const vt = toDate(m.valid_to);
  if (!knownAt) return vt;
  const sup = toDate(m.superseded_at);
  return sup && sup <= knownAt ? vt : null;
}

/*
  A time scale that stretches recent months. Memories span years, but most changes happen in the last
  few weeks; on a linear axis they would collapse into slivers. p = 1 - (age / span) ^ K.
*/
export function makeScale(min, max, K = 0.35) {
  const lo = min.getTime();
  const hi = max.getTime();
  const span = Math.max(hi - lo, 1);
  const x = (d) => {
    const t = Math.min(Math.max(d.getTime(), lo), hi);
    return 1 - Math.pow((hi - t) / span, K);
  };
  const inv = (p) => new Date(hi - Math.pow(1 - Math.min(Math.max(p, 0), 1), 1 / K) * span);
  return { x, inv, min, max };
}

export function ticks(scale, widthPx) {
  const out = [];
  const { min, max } = scale;
  for (let y = min.getFullYear() + 1; y <= max.getFullYear(); y++) out.push({ d: new Date(y, 0, 1), label: String(y), major: true });
  const m = new Date(max.getFullYear(), max.getMonth(), 1);
  for (let i = 0; i < 18; i++) {
    const d = new Date(m.getFullYear(), m.getMonth() - i, 1);
    if (d < min) break;
    if (d.getMonth() === 0) continue;
    out.push({ d, label: d.toLocaleString("en", { month: "short" }), major: false });
  }
  out.sort((a, b) => a.d - b.d);
  const kept = [];
  let lastPx = -Infinity;
  for (const t of out) {
    const px = scale.x(t.d) * widthPx;
    if (px > widthPx - 16) continue; // keep the last label inside the track
    if (px - lastPx >= (t.major ? 34 : 30)) {
      kept.push({ ...t, px });
      lastPx = px;
    } else if (t.major && kept.length) {
      kept[kept.length - 1] = { ...t, px };
      lastPx = px;
    }
  }
  return kept;
}

export const fmtDate = (d) =>
  d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "now";

export const fmtShort = (s) => (s ? new Date(s).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "open");
