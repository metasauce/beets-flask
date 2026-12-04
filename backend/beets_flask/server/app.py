from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import socketio
from fastapi import FastAPI

from ..config.server_config import ServerConfig, init_server_config
from ..logger import log
from .responses import JSONResponse

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Own the database engine for as long as the ASGI application runs."""
    from ..database import dispose_database, setup_database

    setup_database()
    yield
    dispose_database()


def create_app(config: str | ServerConfig | None = None):
    """Build the FastAPI application and wrap it with the Socket.IO ASGI app.

    Configuration lives on ``app.state`` and the database engine is tied to the
    application lifetime; Socket.IO wraps the result so a single ASGI server can
    serve both protocols.
    """
    config = config or os.getenv("BEETSFLASK_ENV", None)
    config = init_server_config(config)
    app = FastAPI(
        lifespan=lifespan,
        default_response_class=JSONResponse,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        max_body_size=config.MAX_CONTENT_LENGTH,
    )
    app.state.config = config

    @app.middleware("http")
    async def scoped_session(request, call_next):
        """Drop the request-scoped SQLAlchemy session once the response is sent."""
        try:
            return await call_next(request)
        finally:
            from ..database.setup import session_factory

            session_factory.remove()

    from .routes import register_routes
    from .routes.exception import register_exception_handlers
    from .websocket import register_socketio, sio

    register_routes(app)
    register_exception_handlers(app)
    register_socketio()

    log.debug("FastAPI app created!")
    # Keep Socket.IO's established protocol and mount it outside FastAPI so the
    # same ASGI server can dispatch both Socket.IO traffic and HTTP routes.
    return socketio.ASGIApp(sio, other_asgi_app=app, socketio_path="/socket.io")
