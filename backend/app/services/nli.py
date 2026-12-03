"""Natural-language inference: does statement A entail / contradict statement B?

Local cross-encoder by default (small DeBERTa, runs fine on a laptop CPU).
The heuristic fallback exists only so tests run without downloading models.
"""
import math
import re
from dataclasses import asdict, dataclass
from functools import lru_cache

from ..config import settings


@dataclass
class NLIScores:
    entailment: float
    contradiction: float
    neutral: float

    def as_dict(self) -> dict:
        return {k: round(v, 3) for k, v in asdict(self).items()}


class LocalNLI:
    def __init__(self, model_name: str):
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name, device="cpu")
        id2label = None
        inner = getattr(self.model, "model", None)
        if inner is not None and getattr(inner, "config", None) is not None:
            id2label = inner.config.id2label
        if not id2label:
            id2label = {0: "contradiction", 1: "entailment", 2: "neutral"}
        self.labels = [id2label[i].lower() for i in range(len(id2label))]

    def score(self, premise: str, hypothesis: str) -> NLIScores:
        raw = self.model.predict([(premise, hypothesis)])[0]
        vals = [float(x) for x in raw]
        already_probs = all(0 <= v <= 1 for v in vals) and abs(sum(vals) - 1) < 1e-3
        if not already_probs:
            m = max(vals)
            exps = [math.exp(v - m) for v in vals]
            s = sum(exps)
            vals = [e / s for e in exps]
        d = dict(zip(self.labels, vals))
        return NLIScores(d.get("entailment", 0.0), d.get("contradiction", 0.0), d.get("neutral", 0.0))


_NEG = {"not", "no", "never", "isn't", "doesn't", "don't", "won't", "cannot", "without"}


def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9.:]+", s.lower()))


class HeuristicNLI:
    """Crude token-overlap NLI. Offline fallback only."""

    def score(self, premise: str, hypothesis: str) -> NLIScores:
        p, h = _tokens(premise), _tokens(hypothesis)
        if not h:
            return NLIScores(0.0, 0.0, 1.0)
        overlap = len(p & h) / len(h)
        neg_flip = bool((p & _NEG)) != bool((h & _NEG))
        if overlap >= 0.999 and not neg_flip:
            return NLIScores(0.95, 0.02, 0.03)
        if overlap >= 0.6:
            # same frame, different values -> likely contradiction
            return NLIScores(0.05, 0.9, 0.05)
        return NLIScores(0.05, 0.05, 0.9)


@lru_cache
def get_nli():
    if settings.nli == "heuristic":
        return HeuristicNLI()
    return LocalNLI(settings.nli_model)
