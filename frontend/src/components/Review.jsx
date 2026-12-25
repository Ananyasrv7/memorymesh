import { api } from "../api";
import { fmtShort } from "../time";

export default function Review({ review, busy, run, onSelect }) {
  const groups = new Map();
  for (const m of review.disputed) {
    const k = `${m.subject}.${m.predicate}`;
    groups.set(k, [...(groups.get(k) || []), m]);
  }
  const empty = review.disputed.length === 0 && review.needs_review.length === 0;

  return (
    <div className="review">
      {empty && (
        <p className="empty">
          Nothing needs a decision. When sources disagree and MemoryMesh can’t settle it on evidence, or a fact’s foundation
          changes, it lands here.
        </p>
      )}

      {[...groups.entries()].map(([k, claims]) => (
        <section key={k} className="review-item">
          <h3>Sources disagree about {k.replace(".", " ").replaceAll("_", " ")}</h3>
          <p className="muted small">Same period, similar trust. MemoryMesh won’t guess; pick the claim that’s right.</p>
          <ul className="claims">
            {claims.map((m) => (
              <li key={m.id}>
                <button className="claim-value linkish" onClick={() => onSelect(m.id)}>
                  {m.object}
                </button>
                <span className="muted small">
                  {m.source.name}, trust {m.source.trust.toFixed(2)}, from {fmtShort(m.valid_from)}
                </span>
                <button className="btn" disabled={busy} onClick={() => run(() => api.resolve(m.id, "accept"), "review")}>
                  Keep this one
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}

      {review.needs_review.map((m) => (
        <section key={m.id} className="review-item flagged">
          <h3>Check: {m.statement}</h3>
          <p className="small">{m.review_reason}</p>
          <p className="muted small">
            Confidence dropped to {(m.confidence * 100).toFixed(0)}% until someone confirms it.
          </p>
          <div className="review-actions">
            <button className="btn" disabled={busy} onClick={() => run(() => api.resolve(m.id, "confirm"), "review")}>
              Still valid
            </button>
            <button className="btn ghost" disabled={busy} onClick={() => run(() => api.resolve(m.id, "retire"), "review")}>
              No longer true
            </button>
            <button className="linkish" onClick={() => onSelect(m.id)}>
              Open
            </button>
          </div>
        </section>
      ))}
    </div>
  );
}
