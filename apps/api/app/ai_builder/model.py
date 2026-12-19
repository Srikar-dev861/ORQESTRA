"""The language-model boundary. Server-side only: the key never leaves the backend (A8-1)."""
import asyncio
import logging
import time
from typing import Protocol

from ..core.config import get_settings
from ..core.errors import AppError

log = logging.getLogger("mint.ai")


class ModelClient(Protocol):
    async def generate(self, system: str, turns: list[dict], schema: dict) -> str:
        """turns: [{"role": "user"|"model", "text": str}]. Returns the raw JSON text of the reply."""


class GeminiClient:
    def __init__(self, api_key: str, model: str, timeout_s: float = 30):
        from google import genai
        from google.genai import types
        self._types = types
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        self.model = model

    async def generate(self, system: str, turns: list[dict], schema: dict) -> str:
        t = self._types
        contents = [t.Content(role=x["role"], parts=[t.Part(text=x["text"])]) for x in turns]
        from google.genai import errors
        started = time.monotonic()
        cfg = t.GenerateContentConfig(system_instruction=system, temperature=0.2,
                                      response_mime_type="application/json", response_json_schema=schema)
        for attempt in range(3):
            try:
                resp = await self._client.aio.models.generate_content(model=self.model, contents=contents, config=cfg)
                break
            except errors.ServerError as e:  # overloaded or transient: short backoff, then give up
                log.warning("model call failed: ServerError %s (attempt %d)", getattr(e, "code", "?"), attempt + 1)
                if attempt == 2:
                    raise AppError(502, "ai_unavailable", "the AI service is busy; try again in a moment") from None
                await asyncio.sleep(1.5 * (attempt + 1))
            except Exception as e:  # never log prompts, replies or the key; only the failure class
                log.warning("model call failed: %s %s", type(e).__name__, getattr(e, "code", ""))
                raise AppError(502, "ai_unavailable", "the AI service did not respond; try again") from None
        log.info("model call ok model=%s ms=%d", self.model, (time.monotonic() - started) * 1000)
        return resp.text or ""


_client: ModelClient | None = None


def get_model() -> ModelClient:
    """FastAPI dependency; tests override it with a fake."""
    global _client
    s = get_settings()
    if not s.gemini_api_key:
        raise AppError(503, "ai_not_configured", "the AI assistant is not configured on this server (GEMINI_API_KEY)")
    if _client is None:
        _client = GeminiClient(s.gemini_api_key, s.gemini_model)
    return _client
