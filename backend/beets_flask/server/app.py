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
    try:
        yield
    finally:
        dispose_database()


def create_app(config: str | ServerConfig | None = None):
    """Build the FastAPI app and wrap it with the Socket.IO ASGI app."""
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

    from .routes import register_routes
    from .routes.exception import register_exception_handlers
    from .websocket import register_socketio, sio

    register_routes(app)
    register_exception_handlers(app)
    register_socketio()

    log.debug("FastAPI app created!")
    return socketio.ASGIApp(sio, other_asgi_app=app, socketio_path="/socket.io")
