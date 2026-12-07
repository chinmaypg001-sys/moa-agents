"""Health check response schemas (never exposes secret values)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SlotHealthStatus(BaseModel):
    """Sanitized status of a configured model slot."""

    role: Literal["panelist", "aggregator"]
    slot_index: int
    label: str
    provider: str
    model: str
    configured: bool


class ProviderCatalogEntry(BaseModel):
    """Sanitized readiness and available model identifiers for a supported provider."""

    provider: str
    display_name: str
    configured: bool
    models: list[str]


class HealthResponse(BaseModel):
    """Service readiness and configuration health response."""

    status: Literal["healthy", "degraded"]
    app_name: str
    version: str
    database: Literal["connected", "error"]
    timestamp: datetime
    active_investigations: int
    models: list[SlotHealthStatus]
    providers: list[ProviderCatalogEntry] = []
