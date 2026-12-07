"""Pydantic schemas for MoA investigations, panelist outputs, aggregation, and SSE."""

import base64
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import ProviderName

ResponseLanguage = Literal["en", "hi", "mr", "kn"]

_ALLOWED_MIME_PREFIXES = ("text/",)
_ALLOWED_EXACT_MIMES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/jpg",
        "image/webp",
        "image/gif",
        "application/pdf",
        "application/json",
    }
)
_MAX_DECODED_BYTES = 5 * 1024 * 1024

InvestigationStatus = Literal[
    "pending",
    "running_panelists",
    "aggregating",
    "completed",
    "failed",
]

PanelistStatus = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "timed_out",
    "empty",
]

AggregationStatus = Literal[
    "pending",
    "running",
    "completed",
    "failed",
    "skipped",
]


class ModelOverride(BaseModel):
    """Optional per-request model override (never accepts API keys or base URLs from client)."""

    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=128)
    provider: ProviderName | None = None
    model: str | None = Field(default=None, min_length=1, max_length=256)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)


class AttachmentInput(BaseModel):
    """Validated file or photo attachment passed alongside an investigation prompt."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=255)
    mime_type: str = Field(..., min_length=3, max_length=128)
    kind: Literal["image", "text", "document"]
    content_base64: str | None = Field(default=None, max_length=8_000_000)
    text_content: str | None = Field(default=None, max_length=100_000)

    @field_validator("mime_type")
    @classmethod
    def validate_mime_type(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized in _ALLOWED_EXACT_MIMES or normalized.startswith(
            _ALLOWED_MIME_PREFIXES
        ):
            return "image/jpeg" if normalized == "image/jpg" else normalized
        raise ValueError(f"Unsupported attachment MIME type: '{value}'.")

    @model_validator(mode="after")
    def validate_payload_content(self) -> "AttachmentInput":
        if self.kind in ("image", "document"):
            if not self.content_base64:
                raise ValueError("Binary/image attachment requires content_base64.")
            try:
                raw = base64.b64decode(self.content_base64, validate=True)
            except Exception as exc:
                raise ValueError("Invalid base64 attachment encoding.") from exc
            if len(raw) > _MAX_DECODED_BYTES:
                raise ValueError("Attachment exceeds 5 MB limit.")
        elif self.kind == "text":
            if self.text_content is None or not self.text_content.strip():
                raise ValueError("Text attachment requires non-empty text_content.")
        return self


class ConversationTurn(BaseModel):
    """Prior user/assistant message for multi-turn follow-up chat."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=25_000)


class InvestigateRequest(BaseModel):
    """Payload to start a new Multi-Model Mixture-of-Agents investigation."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        ...,
        min_length=1,
        max_length=50000,
        description="The exact prompt sent simultaneously to all panelist models.",
        examples=["Compare the CAP theorem and PACELC theorem with real-world database examples."],
    )
    response_language: ResponseLanguage = Field(
        default="en",
        description="Target response language: en (English), hi (Hindi), mr (Marathi), kn (Kannada).",
    )
    attachments: list[AttachmentInput] = Field(
        default_factory=list,
        max_length=5,
        description="Optional uploaded files, photos, or camera captures (max 5).",
    )
    conversation_history: list[ConversationTurn] = Field(
        default_factory=list,
        max_length=20,
        description="Optional prior user/assistant turns for multi-turn chatbot follow-ups.",
    )
    panelists: list[ModelOverride] | None = Field(
        default=None,
        min_length=1,
        max_length=5,
        description="Optional overrides for the configured panelist models (1 to 5 slots). Server-side API keys are always used.",
    )
    aggregator: ModelOverride | None = Field(
        default=None,
        description="Optional override for the aggregator model. Server-side API key is always used.",
    )

    @field_validator("prompt")
    @classmethod
    def validate_prompt_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Prompt must not be blank or whitespace only.")
        return value


class TokenUsageSchema(BaseModel):
    """Normalized token usage metrics returned by an LLM provider."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class PanelistResultSchema(BaseModel):
    """Preserved original response and execution telemetry for a panelist model."""

    model_config = ConfigDict(from_attributes=True)

    slot_index: int
    label: str
    provider: str
    model: str
    status: PanelistStatus
    raw_response: str | None = Field(
        default=None,
        description="Complete verbatim original response from the panelist model.",
    )
    latency_ms: int | None = None
    token_usage: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AggregationResultSchema(BaseModel):
    """Structured synthesis produced by the aggregator model."""

    model_config = ConfigDict(from_attributes=True)

    provider: str
    model: str
    status: AggregationStatus
    consensus: list[str] | None = None
    contradictions: list[str] | None = None
    unique_insights: list[str] | None = None
    missing_information: list[str] | None = None
    final_answer: str | None = None
    raw_response: str | None = None
    latency_ms: int | None = None
    token_usage: dict[str, Any] | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class InvestigateAcceptedResponse(BaseModel):
    """Immediate 202 response returned when an investigation is queued."""

    investigation_id: str
    status: InvestigationStatus
    prompt: str
    stream_url: str
    detail_url: str
    created_at: datetime
    panelists: list[dict[str, Any]]
    aggregator: dict[str, Any]


class InvestigationDetailResponse(BaseModel):
    """Complete investigation state including all panelist responses and aggregation."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    prompt: str
    status: InvestigationStatus
    config_snapshot: dict[str, Any]
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None
    panelists: list[PanelistResultSchema]
    aggregation: AggregationResultSchema | None = None


class InvestigationSummaryItem(BaseModel):
    """Summary entry for listing investigations."""

    id: str
    prompt: str
    status: InvestigationStatus
    successful_panelists: int
    total_panelists: int
    has_aggregation: bool
    created_at: datetime
    completed_at: datetime | None = None


class InvestigationListResponse(BaseModel):
    """Paginated list of investigations."""

    items: list[InvestigationSummaryItem]
    total: int
    limit: int
    offset: int
