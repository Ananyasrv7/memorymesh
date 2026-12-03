"""Thin LLM client over OpenAI-compatible endpoints (Groq first, Gemini as backup)."""
import json
import logging
from functools import lru_cache

from openai import OpenAI

from ..config import settings

log = logging.getLogger("memorymesh.llm")


class LLM:
    def __init__(self):
        self.providers: list[tuple[str, OpenAI, str]] = []
        if settings.groq_api_key:
            self.providers.append(
                ("groq", OpenAI(api_key=settings.groq_api_key, base_url=settings.groq_base_url, timeout=40, max_retries=1), settings.groq_model)
            )
        if settings.gemini_api_key:
            self.providers.append(
                ("gemini", OpenAI(api_key=settings.gemini_api_key, base_url=settings.gemini_base_url, timeout=40, max_retries=1), settings.gemini_model)
            )

    @property
    def available(self) -> bool:
        return bool(self.providers)

    def _call(self, system: str, user: str, json_mode: bool) -> str:
        last_err: Exception | None = None
        for name, client, model in self.providers:
            try:
                kwargs = {"response_format": {"type": "json_object"}} if json_mode else {}
                resp = client.chat.completions.create(
                    model=model,
                    temperature=0,
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                    **kwargs,
                )
                return resp.choices[0].message.content or ""
            except Exception as e:  # try the next provider
                log.warning("LLM provider %s failed: %s", name, e)
                last_err = e
        raise RuntimeError(f"All LLM providers failed: {last_err}")

    def chat(self, system: str, user: str) -> str:
        return self._call(system, user, json_mode=False)

    def chat_json(self, system: str, user: str) -> dict:
        raw = self._call(system, user, json_mode=True)
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw[raw.find("{") :]
        return json.loads(raw)


@lru_cache
def get_llm() -> LLM:
    return LLM()
