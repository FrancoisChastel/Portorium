"""Turn every failure into the error envelope, without leaking internals."""

from __future__ import annotations

import logging
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from portorium.envelope import error_response
from portorium.errors import ApiError

logger = logging.getLogger(__name__)

_HTTP_ERRORS: dict[int, tuple[str, str]] = {
    400: ("invalid_request", "The request could not be read."),
    404: ("not_found", "No such resource."),
    405: ("method_not_allowed", "This method is not allowed on this resource."),
    413: ("payload_too_large", "The request body is too large."),
}
INTERNAL_ERROR = ("internal_error", "An unexpected error occurred.")


_DENIED = frozenset({401, 403})


def _log_denial(request: Request, error: ApiError) -> None:
    """Every refused request leaves a trace: who, what, and under which request id.

    The token itself is never logged, only the subject it authenticated as.
    """
    logger.warning(
        "access_denied",
        extra={
            "status": error.status_code,
            "code": error.code,
            "method": request.method,
            "path": request.url.path,
            "request_id": getattr(request.state, "request_id", None),
            "subject": getattr(request.state, "subject", None),
            **error.log_fields(),
        },
    )


def _api_error(request: Request, exc: Exception) -> JSONResponse:
    error = cast(ApiError, exc)
    if error.status_code in _DENIED:
        _log_denial(request, error)
    return error_response(
        error.status_code, error.code, error.message, error.details, error.headers
    )


def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    """Report where the request is wrong, never the offending input itself."""
    details = [
        {"path": ".".join(str(part) for part in item["loc"]), "message": str(item["msg"])}
        for item in cast(RequestValidationError, exc).errors()
    ]
    return error_response(422, "invalid_request", "The request is not valid.", details)


def _http_error(request: Request, exc: Exception) -> JSONResponse:
    error = cast(StarletteHTTPException, exc)
    fallback = INTERNAL_ERROR if error.status_code >= 500 else _HTTP_ERRORS[400]
    code, message = _HTTP_ERRORS.get(error.status_code, fallback)
    return error_response(error.status_code, code, message)


def _integrity_error(request: Request, exc: Exception) -> JSONResponse:
    """A constraint caught a concurrent change that the service's own checks missed."""
    logger.warning("integrity_conflict", extra={"path": request.url.path})
    return error_response(
        409, "conflict", "The change conflicts with the current state. Reload and try again."
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(IntegrityError, _integrity_error)
