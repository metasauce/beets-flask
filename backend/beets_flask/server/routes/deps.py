"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from beets.library import Library
from beets.ui import _open_library
from fastapi import Depends

from beets_flask.config import get_config


def get_library() -> Library:
    """Open the beets library configured for this instance.

    FastAPI caches the resolved value for the duration of a request, so every
    handler depending on it shares a single library instance.
    """
    return _open_library(get_config().beets_config)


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
