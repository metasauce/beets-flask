"""Tests for the exception handlers.

The handlers are exercised on a bare app so the routes below stay out of the
production API surface.
"""

from __future__ import annotations

import pytest
from confuse import ConfigError
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from beets_flask.server.exceptions import (
    ApiError,
    IntegrityError,
    InvalidUsageError,
    NotFoundError,
)
from beets_flask.server.routes.exception import register_exception_handlers

# path, expected status, expected type, expected message
SERIALIZED_CASES = [
    ("/error/api", 500, "ApiError", "This is a bad request"),
    ("/error/invalidUsage", 400, "InvalidUsageError", "This is a bad request"),
    ("/error/notFound", 404, "NotFoundError", "This is a not found error"),
    ("/error/integrity", 409, "IntegrityError", "This is an integrity error"),
    ("/error/notImplemented", 501, "NotImplementedError", "This is not implemented"),
    ("/error/configError", 400, "ConfigError", "This is a config error"),
    ("/error/fileNotFound", 404, "FileNotFoundError", "This is a file not found error"),
]


@pytest.fixture(name="client")
async def error_client():
    app = FastAPI()
    register_exception_handlers(app)

    def raiser(path: str, exc: Exception):
        async def handler():
            raise exc

        app.add_api_route(path, handler, methods=["GET"])

    raiser("/error/api", ApiError("This is a bad request"))
    raiser("/error/invalidUsage", InvalidUsageError("This is a bad request"))
    raiser("/error/notFound", NotFoundError("This is a not found error"))
    raiser("/error/integrity", IntegrityError("This is an integrity error"))
    raiser("/error/notImplemented", NotImplementedError("This is not implemented"))
    raiser("/error/configError", ConfigError("This is a config error"))
    raiser("/error/fileNotFound", FileNotFoundError("This is a file not found error"))
    raiser("/error/genericError", Exception("An unhandled exception occurred"))

    @app.get("/error/validation")
    async def validation(count: int = 0):
        return {"count": count}

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as client:
        yield client


class TestErrorHandling:
    """The handlers answer every error in the serialized shape."""

    @pytest.mark.parametrize(
        ("path", "status_code", "error_type", "message"), SERIALIZED_CASES
    )
    async def test_serialized_error(
        self, client, path, status_code, error_type, message
    ):
        response = await client.get(path)
        data = response.json()

        assert response.status_code == status_code
        assert data["type"] == error_type
        assert data["message"] == message
        assert data["description"] is not None

    async def test_generic_error_carries_a_trace(self, client):
        response = await client.get("/error/genericError")
        data = response.json()

        assert response.status_code == 500
        assert data["type"] == "Exception"
        assert data["trace"] is not None

    async def test_validation_error(self, client):
        """FastAPI's 422 keeps the shape the frontend parses."""
        response = await client.get("/error/validation?count=abc")
        data = response.json()

        assert response.status_code == 422
        assert data["type"] == "ValidationError"
        assert data["message"] == "Invalid request parameters"
        assert "count" in data["description"]
