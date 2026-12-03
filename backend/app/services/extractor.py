"""Free text -> atomic facts, using the LLM. Existing subjects/predicates are passed in so the
model reuses them instead of inventing synonyms (that is what makes conflict detection work)."""
from __future__ import annotations

import logging
from datetime import datetime

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Memory
from ..schemas import FactIn, TextIn
from .engine import utcnow
from .llm import get_llm

log = logging.getLogger("memorymesh.extractor")

SYSTEM = """You convert text into atomic facts for a long-term memory system.
Return JSON exactly like: {"facts": [ ... ]}
Each fact has:
- subject: the entity, lowercase. Reuse a known subject if it is the same entity.
- predicate: snake_case attribute name. Reuse a known predicate for that subject if it means the same thing.
- object: the value, short (e.g. "3.12", "daily at 02:00", "priya").
- statement: one plain English sentence stating the fact.
- cardinality: "single" if the subject can have only one value at a time for this predicate
  (versions, owners, locations, schedules, who is on call), "multi" if several can hold at once
  (hosted services, skills, tags, members).
- valid_from: ISO date (YYYY-MM-DD) when it became true if the text says or implies it
  ("today", "since Monday" -> resolve against the reference date); otherwise null.
- context: object of scope qualifiers, e.g. {"system": "database"}; {} if none.
- depends_on: list of {"subject": ..., "predicate": ...} that this fact relies on; usually [].
Only extract facts the text actually states. Do not invent facts. Ignore questions and opinions.
If there are no facts, return {"facts": []}."""


def _known(db: Session) -> str:
    rows = db.execute(select(Memory.subject, Memory.predicate).distinct().limit(80)).all()
    by_subj: dict[str, list[str]] = {}
    for s, p in rows:
        by_subj.setdefault(s, []).append(p)
    return "\n".join(f"- {s}: {', '.join(sorted(ps))}" for s, ps in sorted(by_subj.items())) or "(none yet)"


def extract(db: Session, inp: TextIn) -> list[FactIn]:
    llm = get_llm()
    if not llm.available:
        raise RuntimeError("No LLM configured. Add GROQ_API_KEY or GEMINI_API_KEY to backend/.env")
    ref: datetime = inp.observed_at or utcnow()
    user = f"Reference date: {ref.date().isoformat()}\nKnown subjects and predicates:\n{_known(db)}\n\nText:\n{inp.text}"
    data = llm.chat_json(SYSTEM, user)
    facts: list[FactIn] = []
    for raw in data.get("facts", []):
        try:
            raw = {k: v for k, v in raw.items() if v is not None}
            raw.update(source=inp.source, source_kind=inp.source_kind, trust=inp.trust, observed_at=ref)
            if raw.get("cardinality") not in ("single", "multi"):
                raw.pop("cardinality", None)
            raw["context"] = {str(k): str(v) for k, v in (raw.get("context") or {}).items()}
            raw["object"] = str(raw.get("object", ""))
            facts.append(FactIn(**raw))
        except (ValidationError, TypeError, AttributeError) as e:
            log.warning("Skipping malformed fact %s: %s", raw, e)
    return facts
