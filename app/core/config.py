"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ProviderName = Literal[
    "openai",
    "openai_compatible",
    "anthropic",
    "gemini",
    "openrouter",
    "groq",
    "together",
    "deepseek",
    "perplexity",
]

DEFAULT_PROVIDER_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "together": "https://api.together.xyz/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "perplexity": "https://api.perplexity.ai",
    "anthropic": "https://api.anthropic.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai_compatible": "http://127.0.0.1:11434/v1",
}


class ModelSlotConfig(BaseModel):
    """Configuration for a single LLM role (panelist or aggregator)."""

    role: Literal["panelist", "aggregator"]
    slot_index: int = Field(ge=0, le=5)
    label: str
    provider: ProviderName
    model: str
    base_url: str | None = None
    api_key: SecretStr | None = None
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=2048, ge=1, le=32768)

    def resolved_base_url(self) -> str | None:
        if self.base_url and self.base_url.strip():
            return self.base_url.strip().rstrip("/")
        return DEFAULT_PROVIDER_BASE_URLS.get(self.provider)

    def has_api_key(self) -> bool:
        if self.api_key is None:
            return False
        return bool(self.api_key.get_secret_value().strip())

    def to_public_dict(self) -> dict[str, object]:
        """Return a sanitized representation safe to persist and return to clients."""
        return {
            "role": self.role,
            "slot_index": self.slot_index,
            "label": self.label,
            "provider": self.provider,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "configured": self.has_api_key() or self.provider == "openai_compatible",
        }


class Settings(BaseSettings):
    """Typed application settings backed by environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Multi-Model Mixture-of-Agents API"
    app_version: str = "0.1.0"
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    database_url: str = "sqlite+aiosqlite:///./moa.db"
    auth_required: bool = True
    session_ttl_hours: int = Field(default=168, ge=1, le=720)
    session_cookie_name: str = "moa_session"
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ]
    )

    panelist_timeout_seconds: float = Field(default=60.0, gt=0.0, le=300.0)
    aggregator_timeout_seconds: float = Field(default=90.0, gt=0.0, le=600.0)
    http_connect_timeout_seconds: float = Field(default=10.0, gt=0.0, le=60.0)
    http_max_connections: int = Field(default=100, ge=5, le=1000)
    sse_heartbeat_seconds: float = Field(default=15.0, gt=0.5, le=120.0)

    # Provider-level API keys
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    together_api_key: SecretStr | None = None
    deepseek_api_key: SecretStr | None = None
    perplexity_api_key: SecretStr | None = None
    openai_compatible_api_key: SecretStr | None = None

    # Panelist 1
    panelist_1_label: str = "Panelist 1"
    panelist_1_provider: ProviderName = "openai"
    panelist_1_model: str = "gpt-4o-mini"
    panelist_1_base_url: str | None = None
    panelist_1_api_key: SecretStr | None = None
    panelist_1_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    panelist_1_max_tokens: int = Field(default=2048, ge=1, le=32768)

    # Panelist 2
    panelist_2_label: str = "Panelist 2"
    panelist_2_provider: ProviderName = "anthropic"
    panelist_2_model: str = "claude-3-5-sonnet-latest"
    panelist_2_base_url: str | None = None
    panelist_2_api_key: SecretStr | None = None
    panelist_2_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    panelist_2_max_tokens: int = Field(default=2048, ge=1, le=32768)

    # Panelist 3
    panelist_3_label: str = "Panelist 3"
    panelist_3_provider: ProviderName = "gemini"
    panelist_3_model: str = "gemini-3.5-flash-lite"
    panelist_3_base_url: str | None = None
    panelist_3_api_key: SecretStr | None = None
    panelist_3_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    panelist_3_max_tokens: int = Field(default=2048, ge=1, le=32768)

    # Panelist 4 (optional)
    panelist_4_label: str = "Panelist 4"
    panelist_4_provider: ProviderName | None = None
    panelist_4_model: str = "gpt-4o-mini"
    panelist_4_base_url: str | None = None
    panelist_4_api_key: SecretStr | None = None
    panelist_4_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    panelist_4_max_tokens: int = Field(default=2048, ge=1, le=32768)

    # Panelist 5 (optional)
    panelist_5_label: str = "Panelist 5"
    panelist_5_provider: ProviderName | None = None
    panelist_5_model: str = "deepseek-chat"
    panelist_5_base_url: str | None = None
    panelist_5_api_key: SecretStr | None = None
    panelist_5_temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    panelist_5_max_tokens: int = Field(default=2048, ge=1, le=32768)

    # Aggregator
    aggregator_label: str = "Aggregator"
    aggregator_provider: ProviderName = "openai"
    aggregator_model: str = "gpt-4o"
    aggregator_base_url: str | None = None
    aggregator_api_key: SecretStr | None = None
    aggregator_temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    aggregator_max_tokens: int = Field(default=4096, ge=1, le=32768)

    def resolve_api_key(
        self,
        provider: ProviderName,
        slot_override: SecretStr | None = None,
    ) -> SecretStr | None:
        """Resolve slot-specific API key or fall back to provider-level key."""
        if slot_override is not None and slot_override.get_secret_value().strip():
            return slot_override

        provider_key_map: dict[ProviderName, SecretStr | None] = {
            "openai": self.openai_api_key,
            "openai_compatible": self.openai_compatible_api_key or self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
            "openrouter": self.openrouter_api_key,
            "groq": self.groq_api_key,
            "together": self.together_api_key,
            "deepseek": self.deepseek_api_key,
            "perplexity": self.perplexity_api_key,
        }
        candidate = provider_key_map.get(provider)
        if candidate is not None and candidate.get_secret_value().strip():
            return candidate
        return None

    def get_panelist_configs(self) -> list[ModelSlotConfig]:
        """Return the configured panelist model slots (3 core + optional slots 4-5)."""
        slots = [
            ModelSlotConfig(
                role="panelist",
                slot_index=1,
                label=self.panelist_1_label,
                provider=self.panelist_1_provider,
                model=self.panelist_1_model,
                base_url=self.panelist_1_base_url,
                api_key=self.resolve_api_key(
                    self.panelist_1_provider, self.panelist_1_api_key
                ),
                temperature=self.panelist_1_temperature,
                max_tokens=self.panelist_1_max_tokens,
            ),
            ModelSlotConfig(
                role="panelist",
                slot_index=2,
                label=self.panelist_2_label,
                provider=self.panelist_2_provider,
                model=self.panelist_2_model,
                base_url=self.panelist_2_base_url,
                api_key=self.resolve_api_key(
                    self.panelist_2_provider, self.panelist_2_api_key
                ),
                temperature=self.panelist_2_temperature,
                max_tokens=self.panelist_2_max_tokens,
            ),
            ModelSlotConfig(
                role="panelist",
                slot_index=3,
                label=self.panelist_3_label,
                provider=self.panelist_3_provider,
                model=self.panelist_3_model,
                base_url=self.panelist_3_base_url,
                api_key=self.resolve_api_key(
                    self.panelist_3_provider, self.panelist_3_api_key
                ),
                temperature=self.panelist_3_temperature,
                max_tokens=self.panelist_3_max_tokens,
            ),
        ]

        if self.panelist_4_provider is not None:
            slots.append(
                ModelSlotConfig(
                    role="panelist",
                    slot_index=4,
                    label=self.panelist_4_label,
                    provider=self.panelist_4_provider,
                    model=self.panelist_4_model,
                    base_url=self.panelist_4_base_url,
                    api_key=self.resolve_api_key(
                        self.panelist_4_provider, self.panelist_4_api_key
                    ),
                    temperature=self.panelist_4_temperature,
                    max_tokens=self.panelist_4_max_tokens,
                )
            )

        if self.panelist_5_provider is not None:
            slots.append(
                ModelSlotConfig(
                    role="panelist",
                    slot_index=5,
                    label=self.panelist_5_label,
                    provider=self.panelist_5_provider,
                    model=self.panelist_5_model,
                    base_url=self.panelist_5_base_url,
                    api_key=self.resolve_api_key(
                        self.panelist_5_provider, self.panelist_5_api_key
                    ),
                    temperature=self.panelist_5_temperature,
                    max_tokens=self.panelist_5_max_tokens,
                )
            )

        return slots

    def get_aggregator_config(self) -> ModelSlotConfig:
        """Return the independent aggregator model slot."""
        return ModelSlotConfig(
            role="aggregator",
            slot_index=0,
            label=self.aggregator_label,
            provider=self.aggregator_provider,
            model=self.aggregator_model,
            base_url=self.aggregator_base_url,
            api_key=self.resolve_api_key(
                self.aggregator_provider, self.aggregator_api_key
            ),
            temperature=self.aggregator_temperature,
            max_tokens=self.aggregator_max_tokens,
        )

    def collect_secret_values(self) -> list[str]:
        """Collect all configured secret strings for log redaction."""
        candidates = [
            self.openai_api_key,
            self.anthropic_api_key,
            self.gemini_api_key,
            self.openrouter_api_key,
            self.groq_api_key,
            self.together_api_key,
            self.deepseek_api_key,
            self.perplexity_api_key,
            self.openai_compatible_api_key,
            self.panelist_1_api_key,
            self.panelist_2_api_key,
            self.panelist_3_api_key,
            self.panelist_4_api_key,
            self.panelist_5_api_key,
            self.aggregator_api_key,
        ]
        secrets: list[str] = []
        for item in candidates:
            if item is not None:
                val = item.get_secret_value().strip()
                if val:
                    secrets.append(val)
        return secrets


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
