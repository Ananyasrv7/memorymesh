"""Sentence embeddings. Local model by default; a hashing fallback keeps tests offline."""
import hashlib
import math
import re
from functools import lru_cache

from ..config import settings


class HashEmbedder:
    """Deterministic character-trigram hashing embedder (no downloads, for tests only)."""

    def __init__(self, dim: int):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * self.dim
            norm_t = re.sub(r"\s+", " ", t.lower().replace("_", " ")).strip()
            tokens = norm_t.split()
            grams = tokens + [norm_t[i : i + 3] for i in range(max(len(norm_t) - 2, 0))]
            for g in grams:
                h = int(hashlib.md5(g.encode()).hexdigest(), 16)
                vec[h % self.dim] += 1.0 if (h >> 8) % 2 else -1.0
            n = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / n for v in vec])
        return out


class LocalEmbedder:
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name, device="cpu")

    def embed(self, texts: list[str]) -> list[list[float]]:
        vecs = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vecs]


@lru_cache
def get_embedder():
    if settings.embedder == "hash":
        return HashEmbedder(settings.embedding_dim)
    return LocalEmbedder(settings.embedding_model)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)
