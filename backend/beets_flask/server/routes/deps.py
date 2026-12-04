"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

from collections.abc import Iterator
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


LibraryDep = Annotated[Library, Depends(get_library)]
"""Beets library of this instance, opened once per request."""
