from __future__ import annotations

import os

import socketio
from fastapi import FastAPI

from ..config.server_config import ServerConfig, init_server_config
from ..logger import log
from .content_limit import ContentSizeLimitMiddleware
from .responses import JSONResponse
from .routing import RouteCompatibilityMiddleware


def create_app(config: str | ServerConfig | None = None):
    """Build the FastAPI application and wrap it with the Socket.IO ASGI app.

    Configuration lives on ``app.state`` and request cleanup happens in the
    middleware below; Socket.IO wraps the result so a single ASGI server can serve
    both protocols.
    """
    config = config or os.getenv("BEETSFLASK_ENV", None)
    config = init_server_config(config)
    app = FastAPI(
        default_response_class=JSONResponse,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = config
    # Slash compatibility is handled by the routing middleware below.
    app.router.redirect_slashes = False

    from ..database import setup_database

    setup_database()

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
    compatible_app = RouteCompatibilityMiddleware(app, app.routes)
    limited_app = ContentSizeLimitMiddleware(compatible_app, config.MAX_CONTENT_LENGTH)
    return socketio.ASGIApp(sio, other_asgi_app=limited_app, socketio_path="/socket.io")
