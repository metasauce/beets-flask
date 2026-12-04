"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Annotated

from beets.library import Library
from beets.ui import _open_library
from fastapi import Depends

from beets_flask.config import get_config


def get_library() -> Iterator[Library]:
    """Open the beets library for the duration of one request.

    FastAPI caches the resolved value, so every handler in the request shares one
    library. Beets keeps a SQLite connection per thread and opens none of them
    eagerly, so the connections are closed explicitly instead of waiting for GC.
    """
    lib = _open_library(get_config().beets_config)
    try:
        yield lib
    finally:
        lib._close()


async def scoped_session() -> AsyncIterator[None]:
    """Give the request its own database session scope and discard it after.

    Handlers may run in a threadpool, so the scope cannot be thread-local; a
    ``ContextVar`` follows the request across threads instead.
    """
    from beets_flask.database import setup as database_setup

    token = database_setup.new_session_scope()
    try:
        yield
    finally:
        # Only present once the engine is set up; an early failure must keep its
        # original exception.
        factory = getattr(database_setup, "session_factory", None)
        if factory is not None:
            factory.remove()
        database_setup.reset_session_scope(token)


DBSessionDep = Depends(scoped_session)
"""Request-scoped database-session lifecycle dependency for the API."""

LibraryDep = Annotated[Library, Depends(get_library)]
"""Beets library of this instance, opened once per request."""
