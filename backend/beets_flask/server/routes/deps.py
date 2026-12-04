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
    """Discard the thread-local SQLAlchemy session once the request is done.

    This has to be an ``async def`` dependency: a sync generator would run in an
    AnyIO worker thread and clear that thread's registry, while the handlers
    opened their session on the event loop thread.
    """
    try:
        yield
    finally:
        from beets_flask.database import setup as database_setup

        # Cleared only if the engine was set up; a request that failed before
        # that must keep its original exception.
        factory = getattr(database_setup, "session_factory", None)
        if factory is not None:
            factory.remove()


# Beets library of this instance, opened once per request.
LibraryDep = Annotated[Library, Depends(get_library)]
