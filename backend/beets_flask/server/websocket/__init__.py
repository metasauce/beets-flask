from __future__ import annotations

import os
from typing import TYPE_CHECKING, cast

import socketio
from eyconf.validation import ConfigurationError, MultiConfigurationError

from beets_flask.config import get_config
from beets_flask.logger import log

if TYPE_CHECKING:
    from collections.abc import Callable

old_on = socketio.AsyncServer.on


# Gets rid of the type error in the decorator
class TypedAsyncServer(socketio.AsyncServer):
    def on(self, event: str, namespace: str | None = None) -> Callable: ...  # type: ignore


if os.environ.get("PYTEST_CURRENT_TEST", ""):
    client_manager = None
else:
    client_manager = socketio.AsyncRedisManager(
        os.environ.get("REDIS_URL", "redis://"),
        redis_options={"socket_timeout": None},
    )

sio: TypedAsyncServer = cast(
    TypedAsyncServer,
    socketio.AsyncServer(
        async_mode="asgi",
        logger=False,
        engineio_logger=False,
        cors_allowed_origins="*",
        client_manager=client_manager,
    ),
)


def register_socketio() -> None:
    """Register namespaces and optional terminal handlers on the shared server.

    Quart previously wrapped its mutable ``asgi_app`` here. FastAPI is wrapped by
    ``socketio.ASGIApp`` in ``server.app`` instead, so this function only attaches
    event handlers and keeps the existing Socket.IO protocol configuration.
    """
    # Register all socketio namespaces
    from .status import register_status

    register_status()

    terminal_enabled = True
    try:
        terminal_enabled = get_config().data.gui.terminal.enabled
    except (MultiConfigurationError, ConfigurationError):
        # We don't want to let the exception propagate here as it won't
        # reach the frontend.
        # We call the get_config function later in a route, which will
        # propagate errors to the frontend.
        log.debug("Encountered config error. Will raise on next call to get_config()")

    if terminal_enabled:
        log.info("Setting up Web-Terminal")
        from .terminal import register_tmux

        register_tmux()
    else:
        log.info("Web-Terminal is disabled, skipping setup")
