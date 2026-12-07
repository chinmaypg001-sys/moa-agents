"""Abstract base classes and DTOs for LLM providers."""

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

StreamChunkCallback = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class LLMAttachment:
    """Normalized multimodal or text file attachment for an LLM message."""

    name: str
    mime_type: str
    kind: Literal["image", "text", "document"]
    content_base64: str | None = None
    text_content: str | None = None


@dataclass(frozen=True)
class LLMMessage:
    """Single message in a model prompt."""

    role: Literal["system", "user", "assistant"]
    content: str
    attachments: tuple[LLMAttachment, ...] = ()


@dataclass(frozen=True)
class LLMGenerationRequest:
    """Normalized generation request passed to a provider."""

    model: str
    messages: tuple[LLMMessage, ...]
    temperature: float = 0.7
    max_tokens: int = 2048
    response_format_json: bool = False


@dataclass(frozen=True)
class LLMGenerationResult:
    """Normalized generation response preserving exact model output."""

    content: str
    provider: str
    model: str
    latency_ms: int
    token_usage: dict[str, int] | None = None


class BaseLLMProvider(ABC):
    """Abstract async provider interface."""

    provider_name: str

    @abstractmethod
    async def generate(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
    ) -> LLMGenerationResult:
        """Execute a single non-retried generation request within timeout_seconds."""

    async def generate_stream(
        self,
        request: LLMGenerationRequest,
        timeout_seconds: float,
        on_chunk: StreamChunkCallback | None = None,
    ) -> LLMGenerationResult:
        """Stream partial tokens via on_chunk if supported, else return full response."""
        return await self.generate(request, timeout_seconds)
