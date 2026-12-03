import os

# Tests run fully offline: hashing embedder + heuristic NLI, separate database, no LLM keys.
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://memorymesh:memorymesh@localhost:5433/memorymesh_test")
os.environ["EMBEDDER"] = "hash"
os.environ["NLI"] = "heuristic"
os.environ["GROQ_API_KEY"] = ""
os.environ["GEMINI_API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    init_db(drop=True)
    with TestClient(app) as c:
        yield c
