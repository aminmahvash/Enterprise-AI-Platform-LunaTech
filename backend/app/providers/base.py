"""ModelProvider interface (abstraction layer).

The rest of the application depends only on this interface, never on a
concrete provider. Adding a new provider is done by implementing this
interface and registering it in the factory.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import isfinite
from typing import Any, Iterator


class ModelServiceError(RuntimeError):
    """Safe failure without raw transport bodies or connection details."""
    def __init__(self, code, message, status_code=503):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def parse_retry_after(value):
    if not value:
        return None
    try:
        delay = float(value)
    except (ValueError, TypeError):
        try:
            when = parsedate_to_datetime(value)
            delay = (when - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0.0, delay) if isfinite(delay) else None


@dataclass
class ModelResponse:
    """Unified response returned by generate()/chat().

    - ``content``: the generated text.
    - ``usage``: real token usage reported by the provider (input / output /
      total), or ``None`` when the provider does not report usage (e.g. a
      local model with no telemetry). This value is never guessed.
    - ``provider``: the provider name that produced the response.
    """

    content: str
    usage: dict[str, int] | None = None
    provider: str = ""
    model: str = ""
    finish_reason: str | None = None


@dataclass
class StreamChunk:
    content: str = ""
    usage: dict[str, int] | None = None
    provider: str = ""
    done: bool = False
    finish_reason: str | None = None
    model: str = ''


class ModelProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, prompt: str, system: str | None = None, max_tokens: int | None = None, **kwargs: Any) -> ModelResponse:
        """Single-turn generation for a given prompt."""

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> ModelResponse:
        """Multi-turn chat conversation."""

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        system: str | None = None,
        max_tokens: int | None = None,
        **kwargs: Any,
    ) -> Iterator[StreamChunk]:
        """Streaming variant.

        Providers may override this. The default implementation falls back to
        a single full response.
        """
        response = self.chat(messages, system=system, max_tokens=max_tokens, **kwargs)
        yield StreamChunk(content=response.content, usage=response.usage, provider=response.provider, done=True, finish_reason=response.finish_reason)

    def embed(self, texts: list[str], **kwargs: Any) -> list[list[float]]:
        """Generate embeddings. Optional; not all providers support it.

        Embeddings are a local/CPU operation for supported providers and do
        not consume chat tokens.
        """
        raise NotImplementedError(f"Provider '{self.name}' does not support embeddings.")
