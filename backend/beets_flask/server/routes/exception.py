"""Exception handlers that keep the error shape the frontend parses.

Every error, from an ``ApiError`` raised in a handler to a Starlette 404, leaves
as ``{"type", "message", "description"}`` so ``APIError`` can read it.
"""

import traceback
from http import HTTPStatus

from confuse import ConfigError
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import Response

from beets_flask import log
from beets_flask.server.exceptions import ApiError, SerializedException
from beets_flask.server.responses import JSONResponse


def _serialized(
    error: Exception,
    status_code: int,
    description: str | None = None,
    trace: str | None = None,
) -> JSONResponse:
    """Render an exception in the shape the frontend parses.

    ``description`` falls back to the exception's docstring.
    """
    payload = SerializedException(
        type=type(error).__name__,
        message=str(error),
        description=description or error.__doc__,
    )
    if trace is not None:
        payload["trace"] = trace
    return JSONResponse(payload, status_code=status_code)


def register_exception_handlers(app: FastAPI) -> None:
    """Install the handlers on ``app``."""

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError) -> Response:
        return _serialized(exc, exc.status_code)

    @app.exception_handler(ConfigError)
    async def handle_config_error(request: Request, exc: ConfigError) -> Response:
        log.error(f"Configuration Error: {exc}")
        return _serialized(exc, status.HTTP_400_BAD_REQUEST)

    @app.exception_handler(NotImplementedError)
    async def handle_not_implemented(
        request: Request, exc: NotImplementedError
    ) -> Response:
        return _serialized(
            exc, status.HTTP_501_NOT_IMPLEMENTED, "This feature is not implemented yet"
        )

    @app.exception_handler(FileNotFoundError)
    async def handle_file_not_found(
        request: Request, exc: FileNotFoundError
    ) -> Response:
        return _serialized(exc, status.HTTP_404_NOT_FOUND, "This file was not found")

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> Response:
        """Normalize Starlette's status/detail pair into the wire format."""
        description = str(exc.detail)
        default_descriptions = {
            400: (
                "The browser (or proxy) sent a request that this server could not "
                "understand."
            ),
            404: (
                "The requested URL was not found on the server. If you entered the "
                "URL manually please check your spelling and try again."
            ),
            405: "The method is not allowed for the requested URL.",
        }
        if description == HTTPStatus(exc.status_code).phrase:
            description = default_descriptions.get(exc.status_code, description)

        error_type = {
            400: "BadRequest",
            404: "NotFound",
            405: "MethodNotAllowed",
            413: "RequestEntityTooLarge",
            415: "UnsupportedMediaType",
        }.get(exc.status_code, type(exc).__name__)
        return JSONResponse(
            SerializedException(
                type=error_type,
                message=f"{exc.status_code} {HTTPStatus(exc.status_code).phrase}: "
                f"{description}",
                description=description,
            ),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> Response:
        """Replace FastAPI's ``{"detail": [...]}``, which ``APIError`` cannot read."""
        problems = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'][1:]) or 'request'}: "
            f"{error['msg']}"
            for error in exc.errors()
        )
        return JSONResponse(
            SerializedException(
                type="ValidationError",
                message="Invalid request parameters",
                description=problems,
            ),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    @app.exception_handler(Exception)
    async def handle_generic_error(request: Request, exc: Exception) -> Response:
        log.exception(f"Unhandled exception: {exc}")
        return _serialized(
            exc,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "An unhandled exception occurred",
            trace="".join(traceback.format_tb(exc.__traceback__)),
        )
