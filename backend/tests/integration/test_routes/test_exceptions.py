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


@pytest.fixture(name="client")
async def error_client():
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/error/api")
    async def error():
        raise ApiError("This is a bad request")

    @app.get("/error/invalidUsage")
    async def invalid_usage():
        raise InvalidUsageError("This is a bad request")

    @app.get("/error/notFound")
    async def not_found():
        raise NotFoundError("This is a not found error")

    @app.get("/error/integrity")
    async def integrity():
        raise IntegrityError("This is an integrity error")

    @app.get("/error/notImplemented")
    async def not_implemented():
        raise NotImplementedError("This is not implemented")

    @app.get("/error/configError")
    async def config_error():
        raise ConfigError("This is a config error")

    @app.get("/error/fileNotFound")
    async def file_not_found():
        raise FileNotFoundError("This is a file not found error")

    @app.get("/error/genericError")
    async def generic_error():
        raise Exception("An unhandled exception occurred")

    @app.get("/error/validation")
    async def validation(count: int = 0):
        return {"count": count}

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as client:
        yield client


class TestErrorHandling:
    """Tests our exception handling capabilities."""

    async def test_api_error(self, client):
        response = await client.get("/error/api")
        data = response.json()
        assert response.status_code == 500

        # Returned data is a SerializedException
        assert data["type"] == "ApiError"
        assert data["message"] == "This is a bad request"
        assert data["description"] is not None

    async def test_invalid_usage(self, client):
        response = await client.get("/error/invalidUsage")
        data = response.json()
        assert response.status_code == 400

        # Returned data is a SerializedException
        assert data["type"] == "InvalidUsageError"
        assert data["message"] == "This is a bad request"
        assert data["description"] is not None

    async def test_not_implemented(self, client):
        response = await client.get("/error/notImplemented")
        data = response.json()
        assert response.status_code == 501

        # Returned data is a SerializedException
        assert data["type"] == "NotImplementedError"
        assert data["message"] == "This is not implemented"
        assert data["description"] is not None

    async def test_integrity_error(self, client):
        response = await client.get("/error/integrity")
        data = response.json()
        assert response.status_code == 409

        # Returned data is a SerializedException
        assert data["type"] == "IntegrityError"
        assert data["message"] == "This is an integrity error"
        assert data["description"] is not None

    async def test_config_error(self, client):
        response = await client.get("/error/configError")
        data = response.json()
        assert response.status_code == 400

        # Returned data is a SerializedException
        assert data["type"] == "ConfigError"
        assert data["message"] == "This is a config error"
        assert data["description"] is not None

    async def test_file_not_found(self, client):
        response = await client.get("/error/fileNotFound")
        data = response.json()
        assert response.status_code == 404

        # Returned data is a SerializedException
        assert data["type"] == "FileNotFoundError"
        assert data["message"] == "This is a file not found error"
        assert data["description"] is not None

    async def test_generic_error(self, client):
        response = await client.get("/error/genericError")
        data = response.json()
        assert response.status_code == 500

        # Returned data is a SerializedException
        assert data["type"] == "Exception"
        assert data["message"] == "An unhandled exception occurred"
        assert data["description"] is not None
        assert data["trace"] is not None

    async def test_not_found(self, client):
        response = await client.get("/error/notFound")
        data = response.json()
        assert response.status_code == 404

        # Returned data is a SerializedException
        assert data["type"] == "NotFoundError"
        assert data["message"] == "This is a not found error"
        assert data["description"] is not None

    async def test_validation_error(self, client):
        """FastAPI's 422 keeps the shape the frontend parses."""
        response = await client.get("/error/validation?count=abc")
        data = response.json()

        assert response.status_code == 422
        assert data["type"] == "ValidationError"
        assert data["message"] == "Invalid request parameters"
        assert "count" in data["description"]
