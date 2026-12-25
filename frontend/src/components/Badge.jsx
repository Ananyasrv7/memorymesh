const ACTION = {
  ADD: { label: "Add", tone: "ink" },
  CORROBORATE: { label: "Corroborate", tone: "current-soft" },
  REPLACE: { label: "Replace", tone: "current" },
  MODIFY: { label: "Modify", tone: "current" },
  COEXIST: { label: "Coexist", tone: "past" },
  REJECT: { label: "Reject", tone: "rejected" },
  DISPUTE: { label: "Dispute", tone: "disputed" },
  REVIEW_ACCEPT: { label: "Reviewed", tone: "review" },
  REVIEW_REJECT: { label: "Reviewed", tone: "review" },
  REVIEW_CONFIRM: { label: "Reviewed", tone: "review" },
  REVIEW_RETIRE: { label: "Reviewed", tone: "review" },
};

const STATUS = {
  active: { label: "Current", tone: "current" },
  historical: { label: "Past", tone: "past" },
  rejected: { label: "Rejected", tone: "rejected" },
  disputed: { label: "Disputed", tone: "disputed" },
};

export function ActionBadge({ action, big = false }) {
  const a = ACTION[action] || { label: action, tone: "ink" };
  return <span className={`badge tone-${a.tone} ${big ? "big" : ""}`}>{a.label}</span>;
}

export function StatusBadge({ memory }) {
  const s = STATUS[memory.status] || { label: memory.status, tone: "ink" };
  return (
    <span className="badge-group">
      <span className={`badge tone-${s.tone}`}>{s.label}</span>
      {memory.needs_review && <span className="badge tone-review">Needs review</span>}
    </span>
  );
}

// Renders "[M8]" citations in answer text as buttons that open the memory
export function Cited({ text, onSelect }) {
  const parts = text.split(/(\[M\d+\])/g);
  return parts.map((p, i) => {
    const m = p.match(/^\[M(\d+)\]$/);
    if (!m) return <span key={i}>{p}</span>;
    return (
      <button key={i} className="cite" onClick={() => onSelect(Number(m[1]))} title="Open this memory">
        M{m[1]}
      </button>
    );
  });
}
