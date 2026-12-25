"""MemoryMesh decision engine.

For every incoming fact it decides one of:
  ADD          nothing related is stored yet
  CORROBORATE  same fact from another source -> confidence goes up, no duplicate row
  REPLACE      contradicts the version true at that time and is newer/more trusted -> old one closed
  MODIFY       refines the current version (adds detail) -> new version, old kept as history
  COEXIST      both can be true: multi-valued attribute, different context, or a different time period
  REJECT       a low-trust source contradicts a trusted one -> kept for audit, never used in answers
  DISPUTE      genuine tie (similar trust, same time) -> both flagged for a human

The rules are deterministic so every decision can be explained. Neural models are used as
evidence: embeddings find candidates, NLI scores contradiction/entailment.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Decision, Memory, MemoryEdge, Source
from ..schemas import FactIn, SlotRef
from .embeddings import cosine, get_embedder
from .nli import NLIScores, get_nli

LIVE = ("active", "historical", "disputed")

DEFAULT_TRUST = {
    "system": 0.95, "wiki": 0.9, "doc": 0.8, "ticket": 0.75, "chat": 0.7,
    "email": 0.7, "user": 0.6, "note": 0.3, "unknown": 0.5,
}

MULTI_HINTS = ("hosts", "member", "tag", "skill", "language", "speaks", "owns", "includes", "contains", "alias", "uses_library")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def norm_subject(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def norm_predicate(p: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", p.strip().lower()).strip("_")


def norm_object(o: str) -> str:
    return re.sub(r"\s+", " ", o.strip().lower()).rstrip(".")


def infer_cardinality(predicate: str) -> str:
    return "multi" if any(h in predicate for h in MULTI_HINTS) else "single"


def d(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m-%d") if dt else "open"


def default_statement(subject: str, predicate: str, obj: str, ctx: dict) -> str:
    scope = f" (for {', '.join(f'{k}={v}' for k, v in ctx.items())})" if ctx else ""
    return f"{subject} {predicate.replace('_', ' ')}: {obj}{scope}"


def _tok(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9.:]+", s.lower()))


@dataclass
class Outcome:
    action: str
    memory: Memory | None
    targets: list[Memory] = field(default_factory=list)
    explanation: str = ""
    scores: dict = field(default_factory=dict)
    cascade: list[Memory] = field(default_factory=list)


class Engine:
    def __init__(self, db: Session):
        self.db = db
        self.s = settings
        self.emb = get_embedder()
        self.nli = get_nli()

    # ------------------------------------------------------------------ public API
    def ingest(self, fact: FactIn) -> Decision:
        now = fact.observed_at or utcnow()
        src = self._source(fact.source, fact.source_kind, fact.trust)
        subject = norm_subject(fact.subject)
        predicate = self._canonical_predicate(subject, norm_predicate(fact.predicate))
        obj = fact.object.strip()
        ctx = {k.strip().lower(): str(v).strip().lower() for k, v in (fact.context or {}).items()}
        vf = fact.valid_from or now
        statement = fact.statement or default_statement(subject, predicate, obj, ctx)
        emb = self.emb.embed([statement])[0]

        slot = self.db.scalars(
            select(Memory)
            .where(Memory.subject == subject, Memory.predicate == predicate, Memory.status.in_(LIVE))
            .order_by(Memory.valid_from, Memory.id)
        ).all()
        cardinality = fact.cardinality or (slot[0].cardinality if slot else infer_cardinality(predicate))

        new = Memory(
            subject=subject, predicate=predicate, object=obj, statement=statement,
            cardinality=cardinality, context=ctx, valid_from=vf, valid_to=None,
            recorded_at=now, superseded_at=None, status="active",
            confidence=round(src.trust, 3), needs_review=False,
            source_id=src.id, corroborating_source_ids=[], embedding=emb,
        )
        new.source = src

        same_scope = [m for m in slot if (m.context or {}) == ctx]
        other_scope = [m for m in slot if (m.context or {}) != ctx]

        if cardinality == "multi":
            out = self._multi(new, same_scope, other_scope, src, now)
        elif same_scope:
            out = self._single(new, same_scope, src, now)
        else:
            out = self._no_slot(new, other_scope, src, now)

        if out.memory is new and new.status != "rejected" and fact.depends_on:
            linked, unresolved = self._link_dependencies(new, fact.depends_on, now)
            if linked:
                out.explanation += " Linked as depending on " + ", ".join(f"#{t.id} ('{t.statement}')" for t in linked) + "; it will be flagged if that changes."
                out.scores["depends_on"] = [t.id for t in linked]
            if unresolved:
                out.scores["unresolved_dependencies"] = unresolved

        decision = self._log(out, fact, now)
        self.db.commit()
        return decision

    def resolve(self, memory_id: int, action: str, note: str | None = None, now: datetime | None = None) -> Decision:
        now = now or utcnow()
        m = self.db.get(Memory, memory_id)
        if m is None:
            raise ValueError("memory not found")
        targets: list[Memory] = []
        cascade: list[Memory] = []

        if action in ("accept", "reject"):
            if m.status != "disputed":
                raise ValueError("memory is not disputed")
            rivals = self._dispute_rivals(m)
            if action == "accept":
                m.status = "active" if m.valid_to is None else "historical"
                for r in rivals:
                    r.status, r.superseded_at = "rejected", now
                    self._edge(m, r, "supersedes", "Dispute resolved by reviewer", now)
                    cascade += self._cascade(r, now, f"reviewer chose '{m.object}' over '{r.object}'")
                targets = rivals
                expl = f"Reviewer accepted #{m.id} ('{m.object}'); rejected {', '.join(f'#{r.id}' for r in rivals) or 'no rivals'}."
            else:
                m.status, m.superseded_at = "rejected", now
                for r in rivals:
                    if not self._dispute_rivals(r, exclude={m.id}):
                        r.status = "active" if r.valid_to is None else "historical"
                targets = rivals
                expl = f"Reviewer rejected #{m.id} ('{m.object}'); rival claim restored."
        elif action in ("confirm", "retire"):
            if not m.needs_review:
                raise ValueError("memory is not flagged for review")
            if action == "confirm":
                m.needs_review, m.review_reason = False, None
                m.confidence = round(m.source.trust, 3)
                for e in self.db.scalars(select(MemoryEdge).where(MemoryEdge.src_id == m.id, MemoryEdge.type == "depends_on")).all():
                    dst = self.db.get(Memory, e.dst_id)
                    if dst and dst.status != "active":
                        current = self._current(dst.subject, dst.predicate, dst.context or {})
                        if current:
                            e.dst_id = current.id
                            e.reason = f"Re-linked to current version #{current.id} after review"
                            targets.append(current)
                expl = f"Reviewer confirmed #{m.id} still holds" + (f"; dependency re-linked to #{targets[0].id}." if targets else ".")
            else:
                m.needs_review, m.status, m.valid_to, m.superseded_at = False, "historical", now, now
                expl = f"Reviewer retired #{m.id}; it is now historical (valid until {d(now)})."
        else:
            raise ValueError("unknown action")

        if note:
            expl += f" Note: {note}"
        decision = self._log(Outcome(f"REVIEW_{action.upper()}", m, targets, expl, {}, cascade), None, now)
        self.db.commit()
        return decision

    # ------------------------------------------------------------------ cases
    def _single(self, new: Memory, versions: list[Memory], src: Source, now: datetime) -> Outcome:
        tol = timedelta(hours=self.s.same_time_tolerance_hours)
        vf = new.valid_from
        covering = [m for m in versions if m.valid_from <= vf + tol and (m.valid_to is None or vf < m.valid_to)]
        cover = covering[-1] if covering else None
        nxt = next((m for m in versions if m.valid_from > vf + tol and m is not cover), None)

        if cover is None:
            first = nxt or versions[0]
            if norm_object(first.object) == norm_object(new.object):
                first.valid_from = min(first.valid_from, vf)
                return self._corroborate(first, src, f"Same value as #{first.id}; validity now known to start {d(first.valid_from)}.")
            if src.trust < self.s.low_trust and first.source.trust >= self.s.trusted:
                return self._reject(new, first, now, f"Low-trust source ({src.trust:.2f}) contradicts trusted #{first.id} ({first.source.trust:.2f}).")
            # A late-arriving record about an earlier period: true then, not now.
            new.valid_to = first.valid_from
            new.status = "historical"
            new.superseded_at = now
            self._add(new)
            self._edge(new, first, "coexists_with", "earlier time period", now)
            return Outcome(
                "COEXIST", new, [first],
                f"Older record arrived late: '{new.object}' was true {d(vf)} → {d(first.valid_from)}, before #{first.id} ('{first.object}'). "
                f"Stored as history; the current answer is unchanged.",
                {"reason": "temporal", "valid_from": d(vf), "valid_to": d(first.valid_from)},
            )

        if norm_object(cover.object) == norm_object(new.object):
            return self._corroborate(cover, src, f"Matches #{cover.id}, which is valid at {d(vf)}.")

        fwd = self.nli.score(new.statement, cover.statement)
        back = self.nli.score(cover.statement, new.statement)
        scores = {"nli_new_vs_old": fwd.as_dict(), "nli_old_vs_new": back.as_dict(), "trust_new": src.trust, "trust_old": cover.source.trust}

        if self._refines(new.object, cover.object, fwd, back):
            if src.trust < self.s.low_trust and cover.source.trust >= self.s.trusted:
                return self._reject(new, cover, now, f"Low-trust source tried to refine trusted #{cover.id}.", scores)
            old_end = cover.valid_to
            cover.valid_to = max(vf, cover.valid_from)
            cover.status = "historical"
            cover.superseded_at = now
            new.valid_to = old_end
            new.status = "active" if old_end is None else "historical"
            self._add(new)
            self._edge(new, cover, "refines", "adds detail to previous version", now)
            superset = bool(_tok(cover.object)) and _tok(cover.object) < _tok(new.object)
            why = "it keeps the old value and adds to it" if superset else f"the new statement entails the old one (NLI {fwd.entailment:.2f})"
            return Outcome(
                "MODIFY", new, [cover],
                f"'{new.object}' refines #{cover.id} ('{cover.object}') instead of contradicting it: {why}. "
                f"Saved as a new version; #{cover.id} kept as history.",
                scores,
            )

        return self._resolve_contradiction(new, cover, src, now, scores)

    def _resolve_contradiction(self, new: Memory, cover: Memory, src: Source, now: datetime, scores: dict, semantic: bool = False) -> Outcome:
        tol = timedelta(hours=self.s.same_time_tolerance_hours)
        vf = new.valid_from
        t_new, t_old = src.trust, cover.source.trust
        how = "semantically contradicts" if semantic else "contradicts"
        nli_c = scores.get("nli_new_vs_old", {}).get("contradiction")
        nli_txt = f" NLI contradiction {nli_c:.2f}." if nli_c is not None else ""

        if t_new < self.s.low_trust and t_old >= self.s.trusted:
            return self._reject(new, cover, now, f"'{new.object}' from a low-trust source ({t_new:.2f}) {how} trusted #{cover.id} ('{cover.object}', {t_old:.2f}).{nli_txt}", scores)

        if abs(vf - cover.valid_from) <= tol:
            diff = t_new - t_old
            if diff >= self.s.trust_margin:
                was_current = cover.status in ("active", "disputed") and cover.valid_to is None
                new.valid_to = cover.valid_to
                new.status = "active" if cover.valid_to is None else "historical"
                cover.status, cover.superseded_at = "rejected", now
                self._add(new)
                self._edge(new, cover, "supersedes", "more trusted source for the same period", now)
                casc = self._cascade(cover, now, f"'{cover.object}' overridden by '{new.object}'") if was_current else []
                return Outcome("REPLACE", new, [cover], f"Both claims cover the same period, but the new source is more trusted ({t_new:.2f} vs {t_old:.2f}). #{cover.id} ('{cover.object}') overridden.{nli_txt}", scores, casc)
            if diff <= -self.s.trust_margin:
                return self._reject(new, cover, now, f"Same period as #{cover.id} but less trusted ({t_new:.2f} vs {t_old:.2f}).{nli_txt}", scores)
            new.status = "disputed"
            cover.status = "disputed"
            self._add(new)
            self._edge(new, cover, "contradicts", "unresolved: similar trust, same period", now)
            return Outcome("DISPUTE", new, [cover], f"'{new.object}' vs #{cover.id} ('{cover.object}'): same period, similar trust ({t_new:.2f} vs {t_old:.2f}). Sent to the review inbox instead of guessing.{nli_txt}", scores)

        # New fact is later in world time -> the world changed.
        if t_new < t_old - self.s.replace_trust_slack:
            new.status = "disputed"
            cover.status = "disputed"
            self._add(new)
            self._edge(new, cover, "contradicts", "newer but much less trusted", now)
            return Outcome("DISPUTE", new, [cover], f"'{new.object}' is newer than #{cover.id} ('{cover.object}') but far less trusted ({t_new:.2f} vs {t_old:.2f}). Needs a human.{nli_txt}", scores)

        was_current = cover.status in ("active", "disputed") and cover.valid_to is None
        old_end = cover.valid_to
        cover.valid_to = vf
        cover.status = "historical"
        cover.superseded_at = now
        new.valid_to = old_end
        new.status = "active" if old_end is None else "historical"
        self._add(new)
        self._edge(new, cover, "supersedes", f"newer fact from {d(vf)}", now)
        casc = self._cascade(cover, now, f"'{cover.object}' → '{new.object}'") if was_current else []
        extra = f" {len(casc)} dependent memor{'y' if len(casc) == 1 else 'ies'} flagged for review." if casc else ""
        return Outcome(
            "REPLACE", new, [cover],
            f"'{new.object}' {how} #{cover.id} ('{cover.object}') and is newer in world time ({d(vf)} > {d(cover.valid_from)}). "
            f"#{cover.id} is now history, valid {d(cover.valid_from)} → {d(vf)}.{nli_txt}{extra}",
            scores, casc,
        )

    def _no_slot(self, new: Memory, other_scope: list[Memory], src: Source, now: datetime) -> Outcome:
        # Paraphrase / contradiction stored under a different predicate for the same subject?
        cands = self.db.scalars(
            select(Memory).where(
                Memory.subject == new.subject, Memory.predicate != new.predicate,
                Memory.status.in_(("active", "disputed")), Memory.valid_to.is_(None),
            )
        ).all()
        best: tuple[float, Memory] | None = None
        for c in cands:
            if (c.context or {}) != new.context:
                continue
            sim = cosine(new.embedding, list(c.embedding))
            if sim >= self.s.semantic_candidate_threshold and (best is None or sim > best[0]):
                best = (sim, c)
        if best:
            sim, c = best
            fwd = self.nli.score(new.statement, c.statement)
            back = self.nli.score(c.statement, new.statement)
            scores = {"similarity": round(sim, 3), "nli_new_vs_old": fwd.as_dict(), "nli_old_vs_new": back.as_dict(), "trust_new": src.trust, "trust_old": c.source.trust}
            if fwd.entailment >= self.s.nli_entailment_threshold and back.entailment >= self.s.nli_entailment_threshold:
                out = self._corroborate(c, src, f"Paraphrase of #{c.id} (similarity {sim:.2f}, mutual entailment).")
                out.scores.update(scores)
                return out
            if max(fwd.contradiction, back.contradiction) >= self.s.nli_contradiction_threshold:
                return self._resolve_contradiction(new, c, src, now, scores, semantic=True)

        self._add(new)
        live_other = [m for m in other_scope if m.status in ("active", "disputed") and m.valid_to is None]
        if live_other:
            for m in live_other[:5]:
                self._edge(new, m, "coexists_with", "different context", now)
            scopes = "; ".join(f"#{m.id} {m.context or 'general'} = '{m.object}'" for m in live_other[:3])
            return Outcome("COEXIST", new, live_other, f"Same attribute but a different context ({new.context or 'general'}), so both hold. Others: {scopes}.", {"reason": "context"})
        return Outcome("ADD", new, [], "No related memory existed; stored as new knowledge.", {})

    def _multi(self, new: Memory, same_scope: list[Memory], other_scope: list[Memory], src: Source, now: datetime) -> Outcome:
        live = [m for m in same_scope if m.status in ("active", "disputed") and m.valid_to is None]
        for m in live:
            if norm_object(m.object) == norm_object(new.object):
                return self._corroborate(m, src, f"Already known as #{m.id}.")
        if live:
            self._add(new)
            for m in live[:5]:
                self._edge(new, m, "coexists_with", "multi-valued attribute", now)
            return Outcome("COEXIST", new, live, f"'{new.predicate}' can hold several values at once, so '{new.object}' is added alongside {', '.join(repr(m.object) for m in live[:4])}.", {"reason": "multi-valued"})
        return self._no_slot(new, other_scope, src, now)

    # ------------------------------------------------------------------ helpers
    def _refines(self, new_obj: str, old_obj: str, fwd: NLIScores, back: NLIScores) -> bool:
        n, o = _tok(new_obj), _tok(old_obj)
        if o and o < n:
            return True
        return fwd.entailment >= self.s.nli_entailment_threshold and back.entailment < 0.5 and fwd.contradiction < 0.3

    def _corroborate(self, m: Memory, src: Source, why: str) -> Outcome:
        ids = list(m.corroborating_source_ids or [])
        before = m.confidence
        if src.id != m.source_id and src.id not in ids:
            ids.append(src.id)
            m.corroborating_source_ids = ids
            m.confidence = round(min(0.99, m.confidence + (1 - m.confidence) * 0.5 * src.trust), 3)
        return Outcome("CORROBORATE", m, [m], f"{why} Confidence {before:.2f} → {m.confidence:.2f}.", {"confidence_before": before, "confidence_after": m.confidence})

    def _reject(self, new: Memory, against: Memory, now: datetime, why: str, scores: dict | None = None) -> Outcome:
        new.status = "rejected"
        new.superseded_at = now
        new.confidence = round(new.confidence * 0.5, 3)
        self._add(new)
        self._edge(new, against, "contradicts", "rejected", now)
        return Outcome("REJECT", new, [against], why + " Kept for audit, excluded from answers.", scores or {})

    def _cascade(self, root: Memory, now: datetime, reason: str, max_depth: int = 3) -> list[Memory]:
        flagged: list[Memory] = []
        seen = {root.id}
        frontier = [(root, 1)]
        while frontier:
            m, depth = frontier.pop(0)
            if depth > max_depth:
                continue
            deps = self.db.scalars(
                select(Memory)
                .join(MemoryEdge, MemoryEdge.src_id == Memory.id)
                .where(MemoryEdge.dst_id == m.id, MemoryEdge.type == "depends_on", Memory.status.in_(("active", "disputed")))
            ).all()
            for dep in deps:
                if dep.id in seen:
                    continue
                seen.add(dep.id)
                dep.needs_review = True
                dep.review_reason = (
                    f"It relies on “{root.statement.rstrip('.')}”, which is no longer current ({reason})."
                    if depth == 1 else f"It indirectly relies on “{root.statement.rstrip('.')}”, which is no longer current ({reason})."
                )
                dep.confidence = round(dep.confidence * (self.s.cascade_decay ** (1 / depth)), 3)
                flagged.append(dep)
                frontier.append((dep, depth + 1))
        return flagged

    def _link_dependencies(self, new: Memory, refs: list[SlotRef], now: datetime) -> tuple[list[Memory], list[dict]]:
        linked: list[Memory] = []
        unresolved = []
        for ref in refs:
            subj, pred = norm_subject(ref.subject), norm_predicate(ref.predicate)
            pred = self._canonical_predicate(subj, pred)
            target = self._current(subj, pred, None, at=new.valid_from)
            if target:
                self._edge(new, target, "depends_on", f"relies on {subj}.{pred}", now)
                linked.append(target)
            else:
                unresolved.append({"subject": subj, "predicate": pred})
        return linked, unresolved

    def _current(self, subject: str, predicate: str, ctx: dict | None, at: datetime | None = None) -> Memory | None:
        q = select(Memory).where(Memory.subject == subject, Memory.predicate == predicate, Memory.status.in_(("active", "disputed", "historical")))
        rows = self.db.scalars(q.order_by(Memory.valid_from.desc(), Memory.id.desc())).all()
        for m in rows:
            if ctx is not None and (m.context or {}) != ctx:
                continue
            if at is None:
                if m.status in ("active", "disputed") and m.valid_to is None:
                    return m
            elif m.valid_from <= at + timedelta(hours=self.s.same_time_tolerance_hours) and (m.valid_to is None or at < m.valid_to):
                return m
        return None

    def _dispute_rivals(self, m: Memory, exclude: set[int] | None = None) -> list[Memory]:
        exclude = exclude or set()
        edges = self.db.scalars(
            select(MemoryEdge).where(MemoryEdge.type == "contradicts", or_(MemoryEdge.src_id == m.id, MemoryEdge.dst_id == m.id))
        ).all()
        ids = {e.dst_id if e.src_id == m.id else e.src_id for e in edges} - exclude - {m.id}
        return [r for r in (self.db.get(Memory, i) for i in ids) if r and r.status == "disputed"]

    def _canonical_predicate(self, subject: str, predicate: str) -> str:
        existing = self.db.scalars(select(Memory.predicate).where(Memory.subject == subject).distinct()).all()
        if not existing or predicate in existing:
            return predicate
        vecs = self.emb.embed([predicate.replace("_", " ")] + [p.replace("_", " ") for p in existing])
        best_sim, best = max((cosine(vecs[0], v), p) for v, p in zip(vecs[1:], existing))
        return best if best_sim >= self.s.predicate_merge_threshold else predicate

    def _source(self, name: str, kind: str | None, trust: float | None) -> Source:
        src = self.db.scalar(select(Source).where(Source.name == name))
        if src is None:
            k = (kind or "unknown").lower()
            src = Source(name=name, kind=k, trust=trust if trust is not None else DEFAULT_TRUST.get(k, 0.5))
            self.db.add(src)
            self.db.flush()
        elif trust is not None and trust != src.trust:
            src.trust = trust
        return src

    def _add(self, m: Memory) -> None:
        self.db.add(m)
        self.db.flush()

    def _edge(self, a: Memory, b: Memory, type_: str, reason: str, now: datetime) -> None:
        self.db.add(MemoryEdge(src_id=a.id, dst_id=b.id, type=type_, reason=reason, created_at=now))

    def _log(self, out: Outcome, fact: FactIn | None, now: datetime) -> Decision:
        seq = (self.db.scalar(select(func.max(Decision.seq))) or 0) + 1
        dec = Decision(
            memory_id=out.memory.id if out.memory is not None else None,
            action=out.action,
            target_ids=[t.id for t in out.targets],
            scores=out.scores,
            explanation=out.explanation,
            cascade_ids=[c.id for c in out.cascade],
            input=fact.model_dump(mode="json") if fact else {},
            at=now,
            seq=seq,
        )
        self.db.add(dec)
        self.db.flush()
        return dec
