from __future__ import annotations

import os

import socketio
from fastapi import FastAPI

from ..config.flask_config import ServerConfig, init_server_config
from ..logger import log
from .content_limit import ContentSizeLimitMiddleware
from .context import new_library_state, reset_library_state, reset_request, set_request
from .responses import JSONResponse
from .routing import RouteCompatibilityMiddleware


def create_app(config: str | ServerConfig | None = None):
    """Build the FastAPI application and wrap it with the existing Socket.IO ASGI app.

    Quart previously owned configuration, request teardown, and Socket.IO wrapping;
    those responsibilities now live in ``app.state``, middleware, and the outer
    ASGI wrapper respectively. Route modules and their directory structure remain.
    """
    config = config or os.getenv("BEETSFLASK_ENV", None)
    config = init_server_config(config)
    app = FastAPI(
        default_response_class=JSONResponse,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # FastAPI has no Quart-style ``app.config`` mapping; keep the same settings
    # object on app.state for routes that need application configuration.
    app.state.config = config
    # Slash compatibility is handled below because FastAPI's default is a redirect.
    app.router.redirect_slashes = False

    from ..database import setup_database

    setup_database()

    @app.middleware("http")
    async def request_context(request, call_next):
        """Replace Quart's teardown hook with request-scoped cleanup."""
        request_token = set_request(request)
        library_token = new_library_state()
        try:
            return await call_next(request)
        finally:
            # Quart called teardown_appcontext after each request. Remove the
            # scoped SQLAlchemy session and reset contextvars at the same boundary.
            from ..database.setup import session_factory

            session_factory.remove()
            reset_library_state(library_token)
            reset_request(request_token)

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
    return socketio.ASGIApp(
        sio, other_asgi_app=limited_app, socketio_path="/socket.io"
    )
