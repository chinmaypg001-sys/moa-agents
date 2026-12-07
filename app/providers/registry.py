"""Provider registry managing shared HTTP pooling and provider instantiation."""

import httpx

from app.core.config import ModelSlotConfig
from app.core.exceptions import ProviderConfigurationError
from app.providers.anthropic import AnthropicProvider
from app.providers.base import BaseLLMProvider
from app.providers.gemini import GeminiProvider
from app.providers.openai_compatible import OpenAICompatibleProvider


class ProviderRegistry:
    """Factory for configured LLM providers backed by a shared httpx.AsyncClient."""

    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self._http_client = http_client

    def build_provider(self, slot: ModelSlotConfig) -> BaseLLMProvider:
        """Instantiate the appropriate async provider for a model slot."""
        api_key = slot.api_key.get_secret_value() if slot.api_key else None
        base_url = slot.resolved_base_url()

        if slot.provider in {
            "openai",
            "openai_compatible",
            "openrouter",
            "groq",
            "together",
            "deepseek",
            "perplexity",
        }:
            return OpenAICompatibleProvider(
                client=self._http_client,
                provider_name=slot.provider,
                base_url=base_url,
                api_key=api_key,
            )
        if slot.provider == "anthropic":
            return AnthropicProvider(
                client=self._http_client,
                base_url=base_url,
                api_key=api_key,
            )
        if slot.provider == "gemini":
            return GeminiProvider(
                client=self._http_client,
                base_url=base_url,
                api_key=api_key,
            )

        raise ProviderConfigurationError(f"Unsupported provider: {slot.provider}")
