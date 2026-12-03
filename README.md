# MemoryMesh — conflict-aware long-term memory for AI systems

> SNH'26 · AI Track · **SNH-AI-03: MemoryMesh**

AI assistants and agents that "remember" usually just **append**. When the world changes, the old fact stays,
and retrieval happily returns `Python 3.10`, `Python 3.12` and an intern's `Python 2.7` side by side.
The model then guesses.

MemoryMesh is a memory layer that **decides** what every new piece of information means for what it already knows:
replace it, refine it, keep both, or reject it. And it can explain every decision.

---

## What it does

| Decision | When | What happens |
|---|---|---|
| **ADD** | Nothing related is known | Stored as new knowledge |
| **CORROBORATE** | Same fact from another source | No duplicate; confidence goes up |
| **REPLACE** | Contradicts the current value and is newer (world time) or more trusted | Old memory closed (`valid_to` set) and kept as history; dependents flagged |
| **MODIFY** | Refines the current value (adds detail) | New version linked to the old one |
| **COEXIST** | Both can be true: multi-valued attribute, different context, or a different time period | Both kept, linked |
| **REJECT** | Low-trust source contradicts a trusted memory | Kept for audit, never used in answers |
| **DISPUTE** | Genuine tie: same period, similar trust | Both flagged for a human in the review inbox |

Key ideas:

- **Bi-temporal memory.** Every memory has *valid time* (`valid_from → valid_to`, when it was true in the world)
  and *transaction time* (`recorded_at`, `superseded_at`, when we learned it / stopped believing it).
  You can ask *"what was true on 1 Nov?"* and *"what did we believe on 1 Nov?"* and get different, correct answers.
  An old document that arrives late is filed into history instead of overwriting the present.
- **Provenance and trust.** Every memory keeps its source, the source's trust score and corroborating sources.
- **Dependency cascade.** Memories can depend on others. When a prerequisite is replaced, everything built on it is
  flagged *needs review* and loses confidence, transitively.
- **Explainable decisions.** Rules are deterministic; neural models provide the evidence (embedding similarity, NLI
  entailment/contradiction scores). Every decision is logged with its inputs, scores and a plain-English explanation.
- **Context-aware retrieval.** "Who is on call?" depends on *for which system*. Context-scoped memories coexist and are
  filtered at query time.

## How it works

```
text ──► LLM fact extraction ──► normalise (subject, predicate, object, context, valid_from, source)
                                        │
                                        ▼
            candidates: same slot (subject+predicate)  +  semantically similar memories (pgvector)
                                        │
                                        ▼
            evidence: value comparison · NLI (DeBERTa cross-encoder) · source trust · time intervals
                                        │
                                        ▼
            decision policy ──► ADD / CORROBORATE / REPLACE / MODIFY / COEXIST / REJECT / DISPUTE
                                        │
                                        ▼
            apply: close/open validity windows · typed edges · dependency cascade · audit log
```

Retrieval filters by validity at the requested time, belief at the requested time, status and context, then ranks by
vector similarity. Answers cite memory ids (e.g. `[M8]`).

## Stack

FastAPI · PostgreSQL 16 + pgvector (HNSW index) · SQLAlchemy 2 · sentence-transformers
(`BAAI/bge-small-en-v1.5` embeddings, `cross-encoder/nli-deberta-v3-small` NLI, both run locally on CPU) ·
Groq / Gemini via OpenAI-compatible APIs (extraction and answer wording only) · Docker Compose · pytest

## Run it

Requirements: Docker Desktop, Python 3.10–3.12.

```bash
# 1. database
docker compose up -d

# 2. backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then paste your GROQ_API_KEY (and optionally GEMINI_API_KEY)

python -m scripts.check_setup   # checks DB, downloads + tests the local models, tests the LLM key
python -m scripts.demo_cli      # runs the demo story with the real models, prints every decision
uvicorn app.main:app --reload   # API at http://localhost:8000, docs at http://localhost:8000/docs
```

Tests (offline, no keys or model downloads needed):

```bash
cd backend && pytest -q
```

## Demo scenario: "Acme Infra"

`backend/data/demo_acme.json` replays two months of conflicting infrastructure knowledge. Highlights:

1. Wiki says `api-prod` runs Python 3.10; `payments-service` is certified on that runtime (dependency).
2. Slack repeats 3.10 → **CORROBORATE**.
3. Deploy bot reports the upgrade to 3.12 → **REPLACE**; the payments certification is flagged for review.
4. A 2024 runbook arrives late saying 3.9 → **COEXIST** as history (valid 2024-03 → 2026-06); current answer unchanged.
5. Intern notes say 2.7 → **REJECT**.
6. Backup schedule extended → **MODIFY**. Two sources disagree on the region → **DISPUTE**.
7. Free-text Slack message → LLM extraction → **REPLACE** of the backup schedule.

Step through it via `POST /api/demo/step`, or run it all with `POST /api/demo/run`.

## API (main endpoints)

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/ingest/fact` | Ingest one structured fact |
| POST | `/api/ingest/text` | Ingest free text (LLM extracts facts) |
| POST | `/api/query` | Ask a question (`as_of`, `known_at`, `context`, `mode=memorymesh|naive`) |
| GET | `/api/memories` | List memories (optionally as of a time) |
| GET | `/api/memories/{id}` | Memory with edges, decisions and full version history |
| GET | `/api/graph` | Nodes/links for the memory graph |
| GET | `/api/decisions` | Audit log |
| GET/POST | `/api/review`, `/api/review/{id}` | Review inbox: resolve disputes, confirm/retire flagged memories |
| GET/POST | `/api/demo`, `/api/demo/step`, `/api/demo/run`, `/api/demo/reset` | Demo scenario |

## Related work

Long-term memory for LLM agents is an active area. Mem0 uses an LLM to choose add/update/delete operations, and
Zep/Graphiti maintains a temporal knowledge graph. MemoryMesh is an independent implementation built for this
hackathon. Where it differs: deterministic, auditable decision rules with NLI evidence; source trust as a first-class
input; explicit REJECT/DISPUTE states with a human review inbox; and dependency-cascade invalidation.

## Third-party components and disclosure

- Models: `BAAI/bge-small-en-v1.5`, `cross-encoder/nli-deberta-v3-small` (Hugging Face), Llama 3.3 70B via Groq, Gemini via Google AI Studio.
- Libraries: FastAPI, SQLAlchemy, pgvector, sentence-transformers, OpenAI Python SDK.
- Development was AI-assisted (Claude).
- The demo company "Acme" and all of its data are fictional.
