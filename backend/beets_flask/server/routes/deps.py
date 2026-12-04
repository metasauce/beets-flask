"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

from collections.abc import Generator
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


def scoped_session() -> Generator[None]:
    """Discard the thread-local SQLAlchemy session once the request is done.

    ``scoped_session`` keeps its session per thread, and every request runs on the
    same event loop thread, so the session has to be dropped at the request
    boundary or it would leak into the next request.
    """
    try:
        yield
    finally:
        from beets_flask.database.setup import session_factory

        session_factory.remove()


# Beets library of this instance, opened once per request.
LibraryDep = Annotated[Library, Depends(get_library)]
