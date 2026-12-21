"""Structured domain and integration exception hierarchy."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base application exception mapped cleanly to HTTP error responses."""

    status_code: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.details = details or {}


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class ValidationDomainError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"


class SchedulingValidationError(ValidationDomainError):
    code = "INVALID_REATTEMPT_SCHEDULE"


class PincodeValidationError(ValidationDomainError):
    code = "PINCODE_VALIDATION_FAILED"


class CustomerOptedOutError(ConflictError):
    code = "CUSTOMER_OPTED_OUT"


class AmbiguousActionStateError(ConflictError):
    """Raised when a caller attempts to retry an UNKNOWN TMS action before reconciling."""

    code = "AMBIGUOUS_ACTION_STATE"


class DuplicateActionError(ConflictError):
    code = "DUPLICATE_ACTION"


class TMSClientError(AppError):
    """Base error for TMS client failures."""

    status_code = 502
    code = "TMS_ERROR"

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        retryable: bool = False,
        ambiguous: bool = False,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code=code, details=details)
        self.http_status = http_status
        self.retryable = retryable
        self.ambiguous = ambiguous


class TMSRateLimitError(TMSClientError):
    status_code = 429
    code = "TMS_RATE_LIMITED"

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message, http_status=429, retryable=True, ambiguous=False)
        self.retry_after = retry_after


class TMSAmbiguousOutcomeError(TMSClientError):
    """Raised when a mutation may have succeeded remotely but the response was lost."""

    status_code = 504
    code = "TMS_AMBIGUOUS_OUTCOME"

    def __init__(self, message: str, *, http_status: int | None = None) -> None:
        super().__init__(message, http_status=http_status, retryable=False, ambiguous=True)


class TMSConflictError(TMSClientError):
    status_code = 409
    code = "TMS_CONFLICT"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(
            message,
            http_status=409,
            retryable=False,
            ambiguous=False,
            details=details,
        )


class TMSServerError(TMSClientError):
    status_code = 502
    code = "TMS_SERVER_ERROR"

    def __init__(self, message: str, *, http_status: int = 500) -> None:
        super().__init__(message, http_status=http_status, retryable=True, ambiguous=False)
