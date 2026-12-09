"""One error shape for the whole API (see docs/contracts.md, section 4).

Every error response looks like:
    {"error": {"code": "scheme_not_found", "message": "...", "details": {...}}}
"""

from __future__ import annotations

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models.contracts import ERROR_HTTP_STATUS, ErrorBody, ErrorCode, ErrorResponse

logger = structlog.get_logger(__name__)

# Which request parameter maps to which error code when validation fails.
_PARAM_ERROR_CODES: dict[tuple[str, str], tuple[ErrorCode, str]] = {
    ("path", "scheme_id"): (ErrorCode.INVALID_SCHEME_ID, "That is not a valid fund code."),
    ("query", "mode"): (ErrorCode.INVALID_MODE, "mode must be 'beginner' or 'advanced'."),
    ("query", "period"): (ErrorCode.INVALID_PERIOD, "That period is not supported."),
}


class ApiError(Exception):
    """Raise this from any endpoint to return the standard error response."""

    def __init__(self, code: ErrorCode, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def error_response(
    code: ErrorCode,
    message: str,
    details: dict | None = None,
    status_code: int | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorBody(code=code, message=message, details=details))
    return JSONResponse(
        status_code=status_code or ERROR_HTTP_STATUS[code],
        content=body.model_dump(mode="json"),
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return error_response(exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"field": ".".join(str(part) for part in err["loc"][1:]), "message": err["msg"]}
            for err in exc.errors()
        ]
        for err in exc.errors():
            key = tuple(err["loc"][:2])
            if key in _PARAM_ERROR_CODES:
                code, message = _PARAM_ERROR_CODES[key]  # type: ignore[index]
                return error_response(code, message, {"errors": errors})
        return error_response(
            ErrorCode.VALIDATION_ERROR, "The request is not valid.", {"errors": errors}
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return error_response(ErrorCode.NOT_FOUND, "We could not find that page.")
        if exc.status_code >= 500:
            return error_response(
                ErrorCode.INTERNAL_ERROR, "Something went wrong on our side.", None, exc.status_code
            )
        return error_response(
            ErrorCode.VALIDATION_ERROR, "The request is not valid.", None, exc.status_code
        )

    @app.exception_handler(Exception)
    async def _unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled_error", path=request.url.path, error=str(exc))
        return error_response(ErrorCode.INTERNAL_ERROR, "Something went wrong on our side.")
