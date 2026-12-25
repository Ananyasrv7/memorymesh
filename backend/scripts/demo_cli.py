"""Runs the Acme demo story with the REAL models from .env and prints each decision.

    python -m scripts.demo_cli          # wipes the main database first!

Every step shows ✓ when MemoryMesh made the decision the scenario expects.
"""
import json
import sys
from pathlib import Path

from app.db import SessionLocal, init_db
from app.schemas import FactIn, TextIn
from app.services.engine import Engine
from app.services.extractor import extract
from app.services.llm import get_llm

DEMO = json.loads((Path(__file__).resolve().parent.parent / "data" / "demo_acme.json").read_text())

if "--yes" not in sys.argv and input("This resets the main database. Continue? [y/N] ").lower() != "y":
    sys.exit(0)

init_db(drop=True)
db = SessionLocal()
eng = Engine(db)
passed = total = 0
for ev in DEMO["events"]:
    if "fact" in ev:
        decs = [eng.ingest(FactIn(**ev["fact"]))]
    elif get_llm().available:
        facts = extract(db, TextIn(**ev["text"]))
        print(f"   LLM extracted: {[f.model_dump(include={'subject', 'predicate', 'object', 'valid_from'}) for f in facts]}")
        decs = [eng.ingest(f) for f in facts]
    else:
        print(f"-- step {ev['step']:>2} skipped (needs LLM key)")
        continue
    for dec in decs:
        dec.input = {**(dec.input or {}), "demo_step": ev["step"]}  # so the dashboard knows this step was played
        db.commit()
        total += 1
        good = dec.action == ev["expect"]
        passed += good
        print(f"{'✓' if good else '✗'}  step {ev['step']:>2} {dec.action:<12} {ev['title']}")
        print(f"      {dec.explanation}")
        if not good:
            print(f"      expected {ev['expect']}; scores: {dec.scores}")
print(f"\n{passed}/{total} decisions as expected")
db.close()
