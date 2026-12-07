"""Domain exceptions and global FastAPI exception handlers."""

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core.logging import investigation_id_ctx

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Base application error mapped cleanly to HTTP error responses."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        error_code: str = "internal_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code
        self.details = details


class InvestigationNotFoundError(AppError):
    """Raised when the requested investigation ID does not exist."""

    def __init__(self, investigation_id: str) -> None:
        super().__init__(
            f"Investigation '{investigation_id}' was not found.",
            status_code=status.HTTP_404_NOT_FOUND,
            error_code="investigation_not_found",
            details={"investigation_id": investigation_id},
        )


class InvalidModelConfigError(AppError):
    """Raised when model slot overrides or settings are invalid."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            status_code=422,
            error_code="invalid_model_config",
            details=details,
        )


class AuthenticationError(AppError):
    """Raised when authentication credentials or session tokens are missing or invalid."""

    def __init__(self, message: str = "Authentication required.") -> None:
        super().__init__(
            message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            error_code="authentication_error",
        )


class ConflictError(AppError):
    """Raised when registering an account with an already taken email or username."""

    def __init__(self, message: str) -> None:
        super().__init__(
            message,
            status_code=status.HTTP_409_CONFLICT,
            error_code="conflict_error",
        )


class ProviderCallError(Exception):
    """Raised when a single LLM provider invocation fails."""

    def __init__(
        self,
        message: str,
        *,
        error_code: str = "provider_error",
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class ProviderConfigurationError(ProviderCallError):
    """Raised when a provider lacks required configuration (e.g. API key)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, error_code="provider_not_configured")


class ProviderTimeoutError(ProviderCallError):
    """Raised when a provider invocation exceeds its configured timeout."""

    def __init__(self, timeout_seconds: float) -> None:
        super().__init__(
            f"Model call timed out after {timeout_seconds:.1f}s.",
            error_code="provider_timeout",
        )


class ProviderEmptyResponseError(ProviderCallError):
    """Raised when a model returns an empty or whitespace-only response."""

    def __init__(self, message: str = "Model returned an empty response.") -> None:
        super().__init__(message, error_code="empty_response")


def _build_error_body(
    error_code: str,
    message: str,
    details: Any = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": {
            "code": error_code,
            "message": message,
        }
    }
    inv_id = investigation_id_ctx.get()
    if inv_id:
        body["error"]["investigation_id"] = inv_id
    if details is not None:
        body["error"]["details"] = details
    return body


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured exception handlers to the FastAPI application."""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "Application error",
            extra={"error_code": exc.error_code, "status_code": exc.status_code},
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=_build_error_body(exc.error_code, exc.message, exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        safe_errors = jsonable_encoder(exc.errors())
        logger.warning("Request validation failed", extra={"errors": safe_errors})
        return JSONResponse(
            status_code=422,
            content=_build_error_body(
                "validation_error",
                "Request validation failed.",
                safe_errors,
            ),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_sqlalchemy_error(
        _request: Request, exc: SQLAlchemyError
    ) -> JSONResponse:
        logger.exception("Database error", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_build_error_body(
                "database_error",
                "A persistence error occurred while processing the request.",
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled server exception", exc_info=exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_build_error_body(
                "internal_server_error",
                "An unexpected internal server error occurred.",
            ),
        )
