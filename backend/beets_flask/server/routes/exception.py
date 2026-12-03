"""API error routes and handlers for the migrated FastAPI application.

Quart previously registered these handlers on an error blueprint with
``app_errorhandler``. FastAPI keeps exception handlers on the application, so
``register_exception_handlers`` installs them explicitly while preserving the
serialized error shape expected by the frontend.
"""

import traceback
from http import HTTPStatus
from typing import cast

from confuse import ConfigError
from fastapi import APIRouter, FastAPI
from starlette.exceptions import HTTPException
from starlette.types import ExceptionHandler

from beets_flask import log
from beets_flask.server.exceptions import (
    ApiError,
    IntegrityError,
    InvalidUsageError,
    NotFoundError,
    SerializedException,
)
from beets_flask.server.responses import JSONResponse

error_router = APIRouter()


def register_exception_handlers(app: FastAPI) -> None:
    """Install the former blueprint-wide handlers on the FastAPI app."""
    app.add_exception_handler(
        NotImplementedError, cast(ExceptionHandler, handle_not_implemented)
    )
    app.add_exception_handler(ApiError, cast(ExceptionHandler, handle_api_exception))
    app.add_exception_handler(
        ConfigError, cast(ExceptionHandler, handle_config_exception)
    )
    app.add_exception_handler(
        FileNotFoundError, cast(ExceptionHandler, handle_file_not_found)
    )
    app.add_exception_handler(HTTPException, cast(ExceptionHandler, handle_exception))
    app.add_exception_handler(Exception, handle_generic_error)


async def handle_not_implemented(request, error: NotImplementedError):
    return JSONResponse(
        SerializedException(
            type=type(error).__name__,
            message=str(error),
            description="This feature is not implemented yet",
        ),
        status_code=501,
    )


async def handle_api_exception(request, exc: ApiError):
    return JSONResponse(
        SerializedException(
            type=type(exc).__name__,
            message=str(exc),
            description=exc.__doc__,
        ),
        status_code=exc.status_code,
    )


async def handle_config_exception(request, error: ConfigError):
    log.error(f"Configuration Error: {error}")
    return JSONResponse(
        SerializedException(
            type=type(error).__name__,
            message=str(error),
            description=error.__doc__,
        ),
        status_code=400,
    )


async def handle_file_not_found(request, error: FileNotFoundError):
    return JSONResponse(
        SerializedException(
            type=type(error).__name__,
            message=str(error),
            description="This file was not found",
        ),
        status_code=404,
    )


async def handle_exception(request, exc: HTTPException):
    """Return API errors as JSON instead of Starlette's default detail object.

    Quart/Werkzeug used named HTTP exception types and descriptions; normalize
    Starlette's status/detail values into that established wire format.
    """
    status_code = exc.status_code
    description = str(exc.detail)
    default_descriptions = {
        400: (
            "The browser (or proxy) sent a request that this server could not "
            "understand."
        ),
        404: (
            "The requested URL was not found on the server. If you entered the URL "
            "manually please check your spelling and try again."
        ),
        405: "The method is not allowed for the requested URL.",
    }
    if description == HTTPStatus(status_code).phrase:
        description = default_descriptions.get(status_code, description)

    error_type = {
        400: "BadRequest",
        404: "NotFound",
        405: "MethodNotAllowed",
        413: "RequestEntityTooLarge",
        415: "UnsupportedMediaType",
    }.get(status_code, type(exc).__name__)
    message = f"{status_code} {HTTPStatus(status_code).phrase}: {description}"
    return JSONResponse(
        SerializedException(
            type=error_type,
            message=message,
            description=description,
        ),
        status_code=status_code,
        headers=exc.headers,
    )


async def handle_generic_error(request, exc: Exception):
    log.exception(f"Unhandled exception: {exc}")
    return JSONResponse(
        SerializedException(
            type=type(exc).__name__,
            message=str(exc),
            description="An unhandled exception occurred",
            trace="".join(traceback.format_tb(exc.__traceback__)),
        ),
        status_code=500,
    )


@error_router.get("/error/api")
async def error():
    raise ApiError("This is a bad request")


@error_router.get("/error/invalidUsage")
async def invalid_usage():
    raise InvalidUsageError("This is a bad request")


@error_router.get("/error/notFound")
async def not_found():
    raise NotFoundError("This is a not found error")


@error_router.get("/error/integrity")
async def integrity():
    raise IntegrityError("This is an integrity error")


@error_router.get("/error/notImplemented")
async def not_implemented():
    raise NotImplementedError("This is not implemented")


@error_router.get("/error/configError")
async def config_error():
    raise ConfigError("This is a config error")


@error_router.get("/error/fileNotFound")
async def file_not_found():
    raise FileNotFoundError("This is a file not found error")


@error_router.get("/error/genericError")
async def generic_error():
    raise Exception("An unhandled exception occurred")
