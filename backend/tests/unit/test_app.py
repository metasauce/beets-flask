import pytest

from beets_flask import database
from beets_flask.server.app import create_app


@pytest.mark.asyncio
async def test_registered_lifespan_disposes_database_after_test_failure(monkeypatch):
    lifecycle_calls = []
    monkeypatch.setattr(
        database, "setup_database", lambda: lifecycle_calls.append("setup")
    )
    monkeypatch.setattr(
        database, "dispose_database", lambda: lifecycle_calls.append("dispose")
    )

    app = create_app("test")
    fastapi_app = app.other_asgi_app

    with pytest.raises(RuntimeError, match="test failure"):
        async with fastapi_app.router.lifespan_context(fastapi_app):
            assert lifecycle_calls == ["setup"]
            raise RuntimeError("test failure")

    assert lifecycle_calls == ["setup", "dispose"]
