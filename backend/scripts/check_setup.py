"""Checks every moving part on YOUR machine: database, local models, LLM key.

Run from the backend folder:  python -m scripts.check_setup
The first run downloads two small models (~400 MB total) from Hugging Face.
"""
import time

from app.config import settings


def step(name):
    print(f"\n▶ {name}")
    return time.time()


def ok(t0, msg=""):
    print(f"  ✓ {msg} ({time.time() - t0:.1f}s)")


t = step("Database")
from app.db import init_db  # noqa: E402

init_db()
ok(t, f"connected to {settings.database_url.split('@')[-1]}, pgvector ready")

t = step(f"Embedding model: {settings.embedding_model}")
from app.services.embeddings import cosine, get_embedder  # noqa: E402

emb = get_embedder()
a, b, c = emb.embed(["api-prod runs Python 3.12", "api-prod uses Python version 3.10", "Priya is on call for databases"])
ok(t, f"similar pair {cosine(a, b):.2f}, unrelated pair {cosine(a, c):.2f}")

t = step(f"NLI model: {settings.nli_model}")
from app.services.nli import get_nli  # noqa: E402

nli = get_nli()
for p, h in [
    ("api-prod runs Python 3.12.", "api-prod runs Python 3.10."),
    ("postgres-main backups run daily at 02:00 and 14:00.", "postgres-main backups run daily at 02:00."),
    ("api-prod is deployed in region ap-south-1.", "api-prod runs Python 3.12."),
]:
    s = nli.score(p, h)
    print(f"  '{p}' vs '{h}'\n     entail={s.entailment:.2f} contradict={s.contradiction:.2f} neutral={s.neutral:.2f}")
ok(t, "NLI loaded")

t = step("LLM")
from app.services.llm import get_llm  # noqa: E402

llm = get_llm()
if not llm.available:
    print("  ✗ No GROQ_API_KEY / GEMINI_API_KEY in backend/.env (needed for free-text ingestion and natural answers)")
else:
    names = ", ".join(n for n, _, _ in llm.providers)
    reply = llm.chat("Reply with exactly: OK", "ping")
    ok(t, f"providers: {names} → replied {reply.strip()[:20]!r}")

print("\nAll checks done.")
