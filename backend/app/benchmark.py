"""MemoryMesh benchmark.

Generates synthetic conflict cases (10 conflict types) and compares three memory strategies:

  * MemoryMesh      - this project
  * Latest-wins     - a key-value memory that overwrites a fact with whatever arrived last
  * Append-only RAG - a vector store that keeps every statement (what naive RAG hands the LLM)

Metrics
  * decision accuracy      - did MemoryMesh choose the expected action? (only MemoryMesh makes decisions)
  * current-answer accuracy - is the set of values the system would answer with exactly the correct set?
  * time-travel accuracy   - "what was true on <date>?" (baselines keep no validity time)
  * clean context          - share of questions where the values handed to the LLM contain nothing outdated or wrong

Two modes
  * structured (default): facts are given as subject/predicate/object -> tests the decision logic
  * text (--text): facts are given as plain sentences and go through LLM extraction -> tests the whole
    pipeline end to end, including the LLM mapping sentences onto existing attributes. Needs an LLM key
    and is slower because of rate limits.

The cases are synthetic and were written to cover each conflict type. Treat the results as a functional
benchmark of conflict handling, not as a measure of real-world accuracy.
"""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from .config import settings
from .db import Base
from .models import Memory
from .schemas import FactIn, TextIn
from .services.engine import Engine, norm_object
from .services.query import visible

RESULTS_PATH = Path(__file__).resolve().parent.parent / "data" / "benchmark_results.json"
UTC = timezone.utc

SOURCES = {
    "Deploy Bot": ("system", 0.95), "CMDB": ("system", 0.95), "Infra Wiki": ("wiki", 0.9),
    "Ops Tickets": ("ticket", 0.75), "#infra Slack": ("chat", 0.7), "Team Chat": ("chat", 0.6),
    "Intern notes": ("note", 0.3), "Old forum post": ("note", 0.25),
}

ENTITIES = ["api-gw", "billing-db", "search-svc", "auth-svc", "web-frontend", "queue-broker", "cache-node",
            "ml-serving", "etl-job", "mail-relay", "vpn-gw", "metrics-db"]

SINGLE_ATTRS = {
    "python_version": ("runs Python {v}", ["3.9", "3.10", "3.11", "3.12", "3.13"]),
    "region": ("is deployed in region {v}", ["ap-south-1", "us-east-1", "eu-west-1", "us-west-2", "ap-southeast-1"]),
    "owner": ("is owned by {v}", ["priya", "ravi", "meera", "arjun", "kabir", "neha"]),
    "replica_count": ("runs with {v} replicas", ["2", "3", "4", "6", "8"]),
    "postgres_version": ("uses Postgres {v}", ["14", "15", "16", "17"]),
    "tls_cert_expiry": ("has a TLS certificate expiring on {v}", ["2026-12-31", "2027-03-31", "2027-06-30", "2027-09-30"]),
}
REFINE_ATTRS = {
    "backup_schedule": ("backups run {v}", [("daily at 02:00", "daily at 02:00 and 14:00"), ("weekly on sunday", "weekly on sunday and wednesday"),
                                              ("nightly", "nightly with weekly full snapshots")]),
    "alert_channel": ("sends alerts to {v}", [("#ops", "#ops and pagerduty"), ("email", "email and slack #alerts")]),
}
MULTI_ATTRS = {
    "hosts_service": ("hosts {v}", ["payments", "checkout", "auth", "search", "reports", "notifications"]),
    "uses_library": ("uses the library {v}", ["fastapi", "celery", "redis-py", "sqlalchemy", "pydantic"]),
}
CTX_ATTR = ("on_call", "has {v} on call for {ctx}", ["priya", "ravi", "meera", "arjun"], ["database", "api", "network", "frontend"])

CATEGORIES = {
    "update": "Newer fact replaces older one",
    "late_old": "Old record arrives late (goes to history)",
    "low_trust": "Unreliable source contradicts trusted fact",
    "refine": "New fact adds detail to old one",
    "multi": "Attribute with several valid values",
    "context": "Same attribute, different context",
    "corroborate": "Same fact from a second source",
    "dispute": "Equally trusted sources disagree",
    "override": "More trusted source, same period",
    "chain": "Three successive updates",
}


@dataclass
class Fact:
    predicate: str
    value: str
    source: str
    valid_from: datetime
    observed_at: datetime
    template: str
    context: dict = field(default_factory=dict)
    cardinality: str | None = None


@dataclass
class Case:
    id: str
    category: str
    subject: str
    facts: list[Fact]
    expected_actions: list[str]          # for facts[1:]
    expected_now: set[str]
    expect_disputed: bool = False
    query_context: dict = field(default_factory=dict)
    travel: tuple[datetime, set[str]] | None = None


def _d(rng: random.Random, start: datetime, lo: int, hi: int) -> datetime:
    return start + timedelta(days=rng.randint(lo, hi))


def make_cases(per_category: int = 12, seed: int = 7) -> list[Case]:
    rng = random.Random(seed)
    cases: list[Case] = []
    base = datetime(2025, 1, 1, tzinfo=UTC)
    n = 0
    for cat in CATEGORIES:
        for i in range(per_category):
            n += 1
            subj = f"{rng.choice(ENTITIES)}-{n:03d}"
            t0 = _d(rng, base, 0, 300)
            t1 = _d(rng, t0, 20, 200)
            t2 = _d(rng, t1, 10, 120)
            obs = lambda t: t + timedelta(days=rng.randint(0, 3), hours=rng.randint(1, 20))  # noqa: E731
            pred, (tpl, vals) = rng.choice(list(SINGLE_ATTRS.items()))
            a, b, c = rng.sample(vals, 3) if len(vals) >= 3 else (*rng.sample(vals, 2), vals[0])
            trusted = rng.choice(["Deploy Bot", "CMDB", "Infra Wiki"])
            mid = rng.choice(["Ops Tickets", "#infra Slack"])
            F = lambda p, v, s, vf, ob, tp=tpl, **kw: Fact(p, v, s, vf, ob, tp, **kw)  # noqa: E731

            if cat == "update":
                facts = [F(pred, a, trusted, t0, obs(t0)), F(pred, b, rng.choice(["Deploy Bot", "CMDB", "Infra Wiki", "Ops Tickets"]), t1, obs(t1))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["REPLACE"], {b}, travel=(t0 + (t1 - t0) / 2, {a}))
            elif cat == "late_old":
                facts = [F(pred, a, trusted, t1, obs(t1)), F(pred, b, rng.choice(["Infra Wiki", "Ops Tickets"]), t0, obs(t1) + timedelta(days=rng.randint(5, 40)))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["COEXIST"], {a}, travel=(t0 + (t1 - t0) / 2, {b}))
            elif cat == "low_trust":
                facts = [F(pred, a, trusted, t0, obs(t0)), F(pred, b, rng.choice(["Intern notes", "Old forum post"]), t1, obs(t1))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["REJECT"], {a})
            elif cat == "refine":
                rp, (rtpl, pairs) = rng.choice(list(REFINE_ATTRS.items()))
                old, new = rng.choice(pairs)
                facts = [F(rp, old, trusted, t0, obs(t0), rtpl), F(rp, new, rng.choice(["Ops Tickets", "Infra Wiki"]), t1, obs(t1), rtpl)]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["MODIFY"], {new}, travel=(t0 + (t1 - t0) / 2, {old}))
            elif cat == "multi":
                mp, (mtpl, mvals) = rng.choice(list(MULTI_ATTRS.items()))
                x, y = rng.sample(mvals, 2)
                facts = [F(mp, x, trusted, t0, obs(t0), mtpl, cardinality="multi"), F(mp, y, trusted, t1, obs(t1), mtpl, cardinality="multi")]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["COEXIST"], {x, y})
            elif cat == "context":
                cp, ctpl, people, ctxs = CTX_ATTR
                p1, p2 = rng.sample(people, 2)
                c1, c2 = rng.sample(ctxs, 2)
                facts = [F(cp, p1, "Infra Wiki", t0, obs(t0), ctpl, context={"system": c1}),
                         F(cp, p2, "Infra Wiki", t0, obs(t0) + timedelta(hours=1), ctpl, context={"system": c2})]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["COEXIST"], {p1}, query_context={"system": c1})
            elif cat == "corroborate":
                facts = [F(pred, a, trusted, t0, obs(t0)), F(pred, a, mid, t1, obs(t1))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["CORROBORATE"], {a})
            elif cat == "dispute":
                facts = [F(pred, a, "#infra Slack", t1, obs(t1)), F(pred, b, "Ops Tickets", t1, obs(t1) + timedelta(hours=2))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["DISPUTE"], {a, b}, expect_disputed=True)
            elif cat == "override":
                facts = [F(pred, a, "Team Chat", t1, obs(t1)), F(pred, b, rng.choice(["CMDB", "Deploy Bot"]), t1, obs(t1) + timedelta(hours=3))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["REPLACE"], {b})
            else:  # chain
                facts = [F(pred, a, trusted, t0, obs(t0)), F(pred, b, trusted, t1, obs(t1)), F(pred, c, trusted, t2, obs(t2))]
                case = Case(f"{cat}-{i}", cat, subj, facts, ["REPLACE", "REPLACE"], {c}, travel=(t1 + (t2 - t1) / 2, {b}))
            for k in range(1, len(case.facts)):  # facts arrive in the listed order
                if case.facts[k].observed_at <= case.facts[k - 1].observed_at:
                    case.facts[k].observed_at = case.facts[k - 1].observed_at + timedelta(hours=1)
            cases.append(case)
    return cases


def sentence(subject: str, f: Fact) -> str:
    body = f.template.format(v=f.value, ctx=(f.context or {}).get("system", ""))
    return f"As of {f.valid_from.date().isoformat()}, {subject} {body}."


# ------------------------------------------------------------------ baselines
def latest_wins_answer(case: Case) -> set[str]:
    last: dict[str, str] = {}
    for f in sorted(case.facts, key=lambda f: f.observed_at):
        last[f.predicate] = f.value  # overwrites, ignoring context, trust and validity time
    return {last[case.facts[0].predicate]}


def append_only_context(case: Case) -> set[str]:
    return {f.value for f in case.facts}


def _norm(v: str) -> str:
    v = norm_object(v)
    return re.sub(r"^(python|postgres)\s+", "", v)


def _subset(a: set[str], b: set[str]) -> bool:
    return {_norm(x) for x in a} <= {_norm(x) for x in b}


def _same(a: set[str], b: set[str]) -> bool:
    return {_norm(x) for x in a} == {_norm(x) for x in b}


# ------------------------------------------------------------------ runner
def _bench_url() -> str:
    return re.sub(r"/[^/]+$", "/memorymesh_test", settings.database_url)


def run(per_category: int = 12, mode: str = "structured", llm_delay: float = 2.5, progress=print) -> dict:
    cases = make_cases(per_category)
    eng = create_engine(_bench_url(), pool_pre_ping=True)
    with eng.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    db = sessionmaker(bind=eng, expire_on_commit=False)()
    engine = Engine(db)
    if mode == "text":
        from .services.extractor import extract

    now = datetime.now(UTC)
    rows = []
    t_start = time.time()
    for ci, case in enumerate(cases):
        actions: list[str] = []
        for fi, f in enumerate(case.facts):
            kind, trust = SOURCES[f.source]
            if mode == "text":
                facts_in = extract(db, TextIn(text=sentence(case.subject, f), source=f.source, source_kind=kind, trust=trust, observed_at=f.observed_at))
                time.sleep(llm_delay)
                decs = [engine.ingest(x) for x in facts_in]
                act = decs[0].action if decs else "NONE"
            else:
                dec = engine.ingest(FactIn(
                    subject=case.subject, predicate=f.predicate, object=f.value, statement=sentence(case.subject, f),
                    cardinality=f.cardinality, context=f.context, valid_from=f.valid_from, source=f.source,
                    source_kind=kind, trust=trust, observed_at=f.observed_at))
                act = dec.action
            if fi > 0:
                actions.append(act)

        mems = db.scalars(select(Memory).where(Memory.subject == case.subject)).all()
        qctx = case.query_context

        def answer_at(as_of):
            vis = [m for m in mems if visible(m, as_of, None) and all((m.context or {}).get(k) in (None, v) for k, v in qctx.items())]
            return {m.object for m in vis}, any(m.status == "disputed" for m in vis)

        mm_now, mm_disputed = answer_at(now)
        mm_ok = _same(mm_now, case.expected_now) and (mm_disputed == case.expect_disputed)
        travel_ok = None
        if case.travel:
            t_at, t_expected = case.travel
            travel_ok = _same(answer_at(t_at)[0], t_expected)

        lw = latest_wins_answer(case)
        ao = append_only_context(case)
        expected_lw = case.expected_now if not case.expect_disputed else set()  # a single overwrite can't express a dispute
        rows.append({
            "id": case.id, "category": case.category, "subject": case.subject,
            "expected_actions": case.expected_actions, "actions": actions,
            "decision_ok": actions == case.expected_actions,
            "expected_now": sorted(case.expected_now), "memorymesh_now": sorted(mm_now), "memorymesh_ok": mm_ok,
            "latest_wins_now": sorted(lw), "latest_wins_ok": _same(lw, expected_lw),
            "append_only_context": sorted(ao), "append_only_ok": _same(ao, case.expected_now) and not case.expect_disputed,
            "travel_ok": travel_ok,
            # "clean context": nothing outdated or wrong among the values handed to the LLM
            "memorymesh_clean": _subset(mm_now, case.expected_now),
            "latest_wins_clean": _subset(lw, case.expected_now),
            "append_only_clean": _subset(ao, case.expected_now),
        })
        if (ci + 1) % 20 == 0:
            progress(f"  {ci + 1}/{len(cases)} cases")

    db.close()
    eng.dispose()
    return summarise(rows, mode, per_category, time.time() - t_start)


def _pct(xs: list[bool]) -> float | None:
    return round(100 * sum(xs) / len(xs), 1) if xs else None


def summarise(rows: list[dict], mode: str, per_category: int, seconds: float) -> dict:
    def block(rs):
        travel = [r["travel_ok"] for r in rs if r["travel_ok"] is not None]
        return {
            "cases": len(rs),
            "memorymesh": {"decision": _pct([r["decision_ok"] for r in rs]), "current": _pct([r["memorymesh_ok"] for r in rs]),
                           "time_travel": _pct(travel), "clean_context": _pct([r["memorymesh_clean"] for r in rs])},
            "latest_wins": {"decision": None, "current": _pct([r["latest_wins_ok"] for r in rs]),
                            "time_travel": 0.0 if travel else None, "clean_context": _pct([r["latest_wins_clean"] for r in rs])},
            "append_only": {"decision": None, "current": _pct([r["append_only_ok"] for r in rs]),
                            "time_travel": 0.0 if travel else None, "clean_context": _pct([r["append_only_clean"] for r in rs])},
        }

    cats = {}
    for cat, label in CATEGORIES.items():
        rs = [r for r in rows if r["category"] == cat]
        cats[cat] = {"label": label, **block(rs)}
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "mode": mode,
        "models": {"embedder": settings.embedding_model if settings.embedder == "local" else "hash (offline test)",
                   "nli": settings.nli_model if settings.nli == "local" else "heuristic (offline test)",
                   "llm": (settings.groq_model if settings.groq_api_key else settings.gemini_model) if mode == "text" else None},
        "per_category": per_category,
        "seconds": round(seconds, 1),
        "overall": block(rows),
        "categories": cats,
        "failures": [r for r in rows if not (r["decision_ok"] and r["memorymesh_ok"] and r["travel_ok"] is not False)][:30],
        "note": "Synthetic cases written to cover each conflict type; a functional benchmark, not real-world accuracy.",
    }


def save(results: dict) -> None:
    RESULTS_PATH.write_text(json.dumps(results, indent=2, default=str))


def load() -> dict | None:
    return json.loads(RESULTS_PATH.read_text()) if RESULTS_PATH.exists() else None
