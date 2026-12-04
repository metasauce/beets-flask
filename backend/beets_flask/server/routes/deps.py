"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from beets.library import Library
from beets.ui import _open_library
from fastapi import Depends
from sqlalchemy.orm import Session

from beets_flask.config import get_config
from beets_flask.database import db_session_factory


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


def get_session() -> Iterator[Session]:
    """Yield a database session for the duration of one request.

    The session commits when the handler returns and rolls back if it raises.
    """
    with db_session_factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
"""Database session of this request, committed when the handler returns."""

LibraryDep = Annotated[Library, Depends(get_library)]
"""Beets library of this instance, opened once per request."""
