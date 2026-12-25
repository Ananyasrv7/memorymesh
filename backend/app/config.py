from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://memorymesh:memorymesh@localhost:5433/memorymesh"

    # "local" = sentence-transformers on your machine, "hash" = tiny offline fallback (tests only)
    embedder: str = "local"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # "local" = cross-encoder NLI model, "heuristic" = offline fallback (tests only)
    nli: str = "local"
    nli_model: str = "cross-encoder/nli-deberta-v3-small"

    # LLM providers (OpenAI-compatible endpoints). Groq first, Gemini as backup.
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"

    # Decision-policy knobs
    low_trust: float = 0.35            # below this, a contradicting source is rejected vs a trusted one
    trusted: float = 0.6               # "trusted" memory threshold for the low-trust rule
    trust_margin: float = 0.2          # trust gap needed to override a same-time claim
    replace_trust_slack: float = 0.3   # newer fact may be this much less trusted and still replace
    same_time_tolerance_hours: float = 1.0
    predicate_merge_threshold: float = 0.88
    semantic_candidate_threshold: float = 0.80
    nli_contradiction_threshold: float = 0.85
    nli_entailment_threshold: float = 0.85
    cascade_decay: float = 0.6
    relevance_margin: float = 0.15     # retrieval keeps memories within this cosine distance of the best hit

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
