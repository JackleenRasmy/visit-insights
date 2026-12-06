from __future__ import annotations

import logging
from typing import Protocol, TypeVar

import ollama
from django.conf import settings
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


class StructuredLLM(Protocol):
    model_name: str

    def generate(self, messages: list[dict[str, str]], schema: type[T]) -> T: ...


class OllamaLLM:
    """Calls a local Ollama model with JSON-schema constrained output."""

    def __init__(self, model: str | None = None, host: str | None = None):
        self.model_name = model or settings.OLLAMA_MODEL
        self.client = ollama.Client(host=host or settings.OLLAMA_HOST, timeout=settings.OLLAMA_TIMEOUT)

    @staticmethod
    def context_size(messages: list[dict[str, str]]) -> int:
        """Smallest context window that fits this prompt plus the answer.

        A bigger window costs memory and time on every request, so short visits
        get a small one and only long notes (e.g. from documents) get a big one.
        """
        prompt_chars = sum(len(m["content"]) for m in messages)
        # ~3 chars/token is a conservative estimate for mixed English/Arabic text.
        needed = prompt_chars // 3 + settings.OLLAMA_MAX_OUTPUT_TOKENS + 256
        size = max(4096, -(-needed // 2048) * 2048)  # round up to a multiple of 2048
        if size > settings.OLLAMA_NUM_CTX:
            raise LLMError(
                f"The notes for this visit are too long to summarise at once (~{prompt_chars // 3:,} tokens). "
                "Shorten the notes, or ask the administrator to increase OLLAMA_NUM_CTX."
            )
        return size

    def generate(self, messages: list[dict[str, str]], schema: type[T]) -> T:
        num_ctx = self.context_size(messages)
        messages = list(messages)
        last_error = None
        for attempt in range(1, settings.OLLAMA_MAX_ATTEMPTS + 1):
            try:
                resp = self.client.chat(
                    model=self.model_name,
                    messages=messages,
                    format=schema.model_json_schema(),
                    options={"temperature": 0, "num_ctx": num_ctx,
                             "num_predict": settings.OLLAMA_MAX_OUTPUT_TOKENS},
                )
            except Exception as exc:  # connection errors, model not found, timeouts
                if "timed out" in str(exc).lower():
                    raise LLMError(
                        f"The AI model did not finish within {settings.OLLAMA_TIMEOUT // 60} minutes. "
                        "This server is slow for long notes; try again, or ask the administrator to "
                        "increase OLLAMA_TIMEOUT or use a faster machine."
                    ) from exc
                raise LLMError(f"Ollama request failed: {exc}") from exc
            content = resp.message.content or ""
            try:
                return schema.model_validate_json(content)
            except ValidationError as exc:
                last_error = exc
                logger.warning("Invalid LLM output (attempt %s): %s", attempt, exc)
                messages += [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": f"The JSON was invalid: {exc}. Return corrected JSON only."},
                ]
        raise LLMError(f"Model returned invalid output after {settings.OLLAMA_MAX_ATTEMPTS} attempts: {last_error}")
