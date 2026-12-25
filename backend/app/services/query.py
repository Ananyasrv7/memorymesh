"""Context- and time-aware retrieval, plus a naive-RAG baseline for comparison."""
from __future__ import annotations

import re

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Memory
from .embeddings import get_embedder
from .engine import d, utcnow
from .llm import get_llm


def visible(m: Memory, as_of: datetime | None = None, known_at: datetime | None = None) -> bool:
    """Was this memory considered true at `as_of`, given what we knew at `known_at`?"""
    if known_at is not None:
        if m.recorded_at > known_at:
            return False  # we had not learned it yet
        if m.status == "rejected" and (m.superseded_at is None or m.superseded_at <= known_at):
            return False
        # valid_to only counts if we had already closed the memory by then
        eff_to = m.valid_to if (m.superseded_at is not None and m.superseded_at <= known_at) else None
    else:
        if m.status == "rejected":
            return False
        eff_to = m.valid_to
    t = as_of or known_at or utcnow()
    return m.valid_from <= t and (eff_to is None or t < eff_to)


def context_ok(m: Memory, ctx: dict) -> bool:
    mc = m.context or {}
    return all(mc.get(k) in (None, v) for k, v in ctx.items())


def slot_history(db: Session, m: Memory) -> list[Memory]:
    return db.scalars(
        select(Memory).where(Memory.subject == m.subject, Memory.predicate == m.predicate).order_by(Memory.valid_from, Memory.id)
    ).all()


def search(db: Session, question: str, as_of=None, known_at=None, context=None, top_k: int = 6, mode: str = "memorymesh") -> list[Memory]:
    qv = get_embedder().embed([question])[0]
    ordered = select(Memory).order_by(Memory.embedding.cosine_distance(qv))
    if mode == "naive":
        # Plain vector RAG: every chunk ever stored, no notion of time, status or trust.
        return db.scalars(ordered.limit(top_k)).all()
    dist = Memory.embedding.cosine_distance(qv).label("dist")
    rows = db.execute(select(Memory, dist).order_by(dist).limit(300)).all()
    ctx = {k.lower(): v.lower() for k, v in (context or {}).items()}
    hits = [(m, d_) for m, d_ in rows if visible(m, as_of, known_at) and context_ok(m, ctx)]
    if not hits:
        return []
    best = hits[0][1]
    # keep only memories about as relevant as the best match, so unrelated facts don't clutter answers
    return [m for m, d_ in hits if d_ <= best + settings.relevance_margin][:top_k]


MM_SYSTEM = """You answer questions using ONLY the memory records provided.
Each record shows its id, validity window, status, source, trust and confidence.
Rules:
- Answer for the reference time given. Records are already filtered to what was valid then.
- Cite record ids like [M12].
- If relevant records are DISPUTED, say the answer is uncertain and state both claims.
- If a relevant record NEEDS REVIEW, give the answer but mention that caveat briefly.
- If the history shows the value changed, you may mention the previous value in one short clause.
- If nothing relevant is present, say you don't know.
Keep it to 1-3 sentences."""

NAIVE_SYSTEM = """Answer the question using the retrieved notes. Cite note ids like [M12]. Keep it to 1-3 sentences."""


def _mm_record(m: Memory) -> str:
    flags = []
    if m.status == "disputed":
        flags.append("DISPUTED")
    if m.needs_review:
        flags.append(f"NEEDS REVIEW: {m.review_reason}")
    ctx = f" context={m.context}" if m.context else ""
    return (
        f"[M{m.id}] {m.statement} | valid {d(m.valid_from)} → {d(m.valid_to)} | status={m.status}{ctx} | "
        f"source={m.source.name} (trust {m.source.trust:.2f}) | confidence={m.confidence:.2f}" + (f" | {'; '.join(flags)}" if flags else "")
    )


def answer(db: Session, question: str, mems: list[Memory], history: dict[str, list[Memory]], mode: str, ref_time: datetime) -> tuple[str, bool]:
    llm = get_llm()
    if mode == "naive":
        notes = "\n".join(f"[M{m.id}] {m.statement}" for m in mems)
        user = f"Question: {question}\n\nRetrieved notes:\n{notes}"
        system = NAIVE_SYSTEM
    else:
        recs = "\n".join(_mm_record(m) for m in mems) or "(none)"
        hist_lines = []
        for key, versions in history.items():
            hist_lines.append(f"{key}: " + " → ".join(f"'{v.object}' ({d(v.valid_from)}, {v.status})" for v in versions))
        user = f"Reference time: {d(ref_time)}\nQuestion: {question}\n\nValid records:\n{recs}\n\nHistory of these attributes:\n" + "\n".join(hist_lines)
        system = MM_SYSTEM

    if llm.available:
        try:
            return clean(llm.chat(system, user)), True
        except Exception:
            pass
    return _fallback(mems, mode), False


def clean(text: str) -> str:
    text = re.sub(r"[【\[]\s*(M\d+)(?:†[^】\]]*)?\s*[】\]]", r"[\1]", text)
    for ch in ("\u2011", "\u2010", "\u2012", "\u00ad"):
        text = text.replace(ch, "-")
    return text.replace("\u202f", " ").replace("\u00a0", " ").strip()


def _fallback(mems: list[Memory], mode: str) -> str:
    if not mems:
        return "I don't have any memory that answers this."
    if mode == "naive":
        return "Top retrieved notes: " + " | ".join(f"{m.statement} [M{m.id}]" for m in mems[:3])
    m = mems[0]
    text = f"{m.statement} [M{m.id}] (valid since {d(m.valid_from)}, source: {m.source.name}, confidence {m.confidence:.2f})."
    if m.status == "disputed":
        text += " Note: this is disputed by another source."
    if m.needs_review:
        text += f" Caveat: {m.review_reason}"
    return text
