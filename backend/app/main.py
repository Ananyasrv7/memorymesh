import json
import logging
from contextlib import asynccontextmanager
from collections import Counter
from datetime import datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import benchmark as bench
from .config import settings
from .db import get_db, init_db
from .models import Decision, Memory, MemoryEdge, Source
from .schemas import (DecisionOut, EdgeOut, FactIn, IngestOut, MemoryOut, QueryIn, QueryOut, ResolveIn, SourceOut, TextIn)
from .services import query as q
from .services.engine import Engine, utcnow
from .services.extractor import extract
from .services.llm import get_llm

logging.basicConfig(level=logging.INFO)
DEMO_PATH = Path(__file__).resolve().parent.parent / "data" / "demo_acme.json"



@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="MemoryMesh", version="0.1.0", description="Conflict-aware long-term memory for AI systems", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"], allow_headers=["*"],
)


def _ingest_out(db: Session, dec: Decision) -> IngestOut:
    mem = db.get(Memory, dec.memory_id) if dec.memory_id else None
    return IngestOut(decision=DecisionOut.model_validate(dec), memory=MemoryOut.model_validate(mem) if mem else None)


# ---------------------------------------------------------------- health / sources
@app.get("/api/health")
def health():
    return {"ok": True, "llm": get_llm().available, "embedder": settings.embedder, "nli": settings.nli}


@app.get("/api/sources", response_model=list[SourceOut])
def sources(db: Session = Depends(get_db)):
    return db.scalars(select(Source).order_by(Source.trust.desc())).all()


# ---------------------------------------------------------------- ingestion
@app.post("/api/ingest/fact", response_model=IngestOut)
def ingest_fact(fact: FactIn, db: Session = Depends(get_db)):
    dec = Engine(db).ingest(fact)
    return _ingest_out(db, dec)


@app.post("/api/ingest/text", response_model=list[IngestOut])
def ingest_text(inp: TextIn, db: Session = Depends(get_db)):
    try:
        facts = extract(db, inp)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    eng = Engine(db)
    return [_ingest_out(db, eng.ingest(f)) for f in facts]


# ---------------------------------------------------------------- reading
@app.get("/api/memories", response_model=list[MemoryOut])
def memories(
    as_of: datetime | None = None, known_at: datetime | None = None, subject: str | None = None,
    include_all: bool = Query(True, description="ignore time filters and return every memory incl. rejected"),
    db: Session = Depends(get_db),
):
    stmt = select(Memory).order_by(Memory.subject, Memory.predicate, Memory.valid_from)
    if subject:
        stmt = stmt.where(Memory.subject == subject.lower())
    rows = db.scalars(stmt).all()
    if include_all and as_of is None and known_at is None:
        return rows
    return [m for m in rows if q.visible(m, as_of, known_at)]


@app.get("/api/memories/{memory_id}")
def memory_detail(memory_id: int, db: Session = Depends(get_db)):
    m = db.get(Memory, memory_id)
    if not m:
        raise HTTPException(404, "memory not found")
    edges = db.scalars(select(MemoryEdge).where(or_(MemoryEdge.src_id == m.id, MemoryEdge.dst_id == m.id))).all()
    decs = db.scalars(
        select(Decision).where(or_(Decision.memory_id == m.id, Decision.target_ids.contains([m.id]))).order_by(Decision.seq)
    ).all()
    return {
        "memory": MemoryOut.model_validate(m),
        "edges": [EdgeOut.model_validate(e) for e in edges],
        "decisions": [DecisionOut.model_validate(x) for x in decs],
        "history": [MemoryOut.model_validate(v) for v in q.slot_history(db, m)],
    }


@app.get("/api/decisions", response_model=list[DecisionOut])
def decisions(limit: int = 100, db: Session = Depends(get_db)):
    return db.scalars(select(Decision).order_by(Decision.seq.desc()).limit(limit)).all()


@app.get("/api/graph")
def graph(as_of: datetime | None = None, known_at: datetime | None = None, include_rejected: bool = True, db: Session = Depends(get_db)):
    """Nodes = subjects + memories; links = subject->memory and typed memory->memory edges."""
    mems = db.scalars(select(Memory)).all()
    filtered = as_of is not None or known_at is not None
    nodes, links, keep = [], [], set()
    for m in mems:
        vis = q.visible(m, as_of, known_at) if filtered else True
        if not include_rejected and m.status == "rejected":
            continue
        keep.add(m.id)
        nodes.append({
            "id": f"m{m.id}", "kind": "memory", "memory_id": m.id, "label": m.object, "statement": m.statement,
            "subject": m.subject, "predicate": m.predicate, "status": m.status, "visible": vis,
            "needs_review": m.needs_review, "confidence": m.confidence, "source": m.source.name,
            "valid_from": m.valid_from, "valid_to": m.valid_to, "context": m.context,
        })
    for s in sorted({m.subject for m in mems}):
        nodes.append({"id": f"s:{s}", "kind": "subject", "label": s})
    for m in mems:
        if m.id in keep:
            links.append({"source": f"s:{m.subject}", "target": f"m{m.id}", "type": m.predicate})
    for e in db.scalars(select(MemoryEdge)).all():
        if e.src_id in keep and e.dst_id in keep:
            links.append({"source": f"m{e.src_id}", "target": f"m{e.dst_id}", "type": e.type, "reason": e.reason})
    return {"nodes": nodes, "links": links}


@app.get("/api/stats")
def stats(db: Session = Depends(get_db)):
    mems = db.scalars(select(Memory)).all()
    decs = db.scalars(select(Decision)).all()
    return {
        "memories": len(mems),
        "by_status": Counter(m.status for m in mems),
        "needs_review": sum(m.needs_review for m in mems),
        "by_action": Counter(x.action for x in decs),
    }


# ---------------------------------------------------------------- review inbox
@app.get("/api/review")
def review(db: Session = Depends(get_db)):
    disputed = db.scalars(select(Memory).where(Memory.status == "disputed").order_by(Memory.subject, Memory.predicate)).all()
    flagged = db.scalars(select(Memory).where(Memory.needs_review.is_(True))).all()
    return {
        "disputed": [MemoryOut.model_validate(m) for m in disputed],
        "needs_review": [MemoryOut.model_validate(m) for m in flagged],
    }


@app.post("/api/review/{memory_id}", response_model=IngestOut)
def resolve(memory_id: int, body: ResolveIn, db: Session = Depends(get_db)):
    try:
        dec = Engine(db).resolve(memory_id, body.action, body.note)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _ingest_out(db, dec)


# ---------------------------------------------------------------- query
@app.post("/api/query", response_model=QueryOut)
def query(body: QueryIn, db: Session = Depends(get_db)):
    mems = q.search(db, body.question, body.as_of, body.known_at, body.context, body.top_k, body.mode)
    history: dict[str, list[Memory]] = {}
    if body.mode == "memorymesh":
        for m in mems[:3]:
            history.setdefault(f"{m.subject}.{m.predicate}", q.slot_history(db, m))
    ref = body.as_of or body.known_at or utcnow()
    text, used_llm = q.answer(db, body.question, mems, history, body.mode, ref)
    return QueryOut(
        answer=text, mode=body.mode, used_llm=used_llm,
        memories=[MemoryOut.model_validate(m) for m in mems],
        history={k: [MemoryOut.model_validate(v) for v in vs] for k, vs in history.items()},
    )


# ---------------------------------------------------------------- benchmark
@app.get("/api/benchmark")
def benchmark_results():
    res = bench.load()
    if res is None:
        raise HTTPException(404, "No benchmark results yet. Run: python -m scripts.benchmark")
    return res


@app.post("/api/benchmark/run")
def benchmark_run(per_category: int = 12):
    res = bench.run(per_category, "structured", progress=lambda *_: None)
    bench.save(res)
    return res


# ---------------------------------------------------------------- demo scenario
def _demo() -> dict:
    return json.loads(DEMO_PATH.read_text())


def _demo_done(db: Session) -> int:
    done = 0
    for inp in db.scalars(select(Decision.input)).all():
        step = (inp or {}).get("demo_step")
        if step:
            done = max(done, int(step))
    return done


@app.get("/api/demo")
def demo_info(db: Session = Depends(get_db)):
    data = _demo()
    done = _demo_done(db)
    for ev in data["events"]:
        ev["done"] = ev["step"] <= done
    return {**data, "next_step": done + 1, "llm": get_llm().available}


def _run_step(db: Session, ev: dict) -> list[IngestOut]:
    eng = Engine(db)
    if "fact" in ev:
        decs = [eng.ingest(FactIn(**ev["fact"]))]
    else:
        if not get_llm().available:
            raise HTTPException(503, "This step needs an LLM key (GROQ_API_KEY or GEMINI_API_KEY in backend/.env).")
        decs = [eng.ingest(f) for f in extract(db, TextIn(**ev["text"]))]
        if not decs:
            raise HTTPException(422, "The LLM extracted no facts from this text.")
    for dec in decs:
        dec.input = {**(dec.input or {}), "demo_step": ev["step"]}
    db.commit()
    return [_ingest_out(db, dec) for dec in decs]


@app.post("/api/demo/step", response_model=list[IngestOut])
def demo_step(db: Session = Depends(get_db)):
    done = _demo_done(db)
    events = [e for e in _demo()["events"] if e["step"] == done + 1]
    if not events:
        raise HTTPException(400, "Demo finished. Reset to start again.")
    return _run_step(db, events[0])


@app.post("/api/demo/run", response_model=list[IngestOut])
def demo_run(include_llm_steps: bool = False, db: Session = Depends(get_db)):
    out: list[IngestOut] = []
    done = _demo_done(db)
    for ev in _demo()["events"]:
        if ev["step"] <= done:
            continue
        if ev.get("requires_llm") and not (include_llm_steps and get_llm().available):
            break
        out += _run_step(db, ev)
    return out


@app.post("/api/demo/reset")
def demo_reset():
    init_db(drop=True)
    return {"ok": True}
