"""Dependencies shared by the FastAPI route handlers."""

from __future__ import annotations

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


# Beets library of this instance, opened once per request.
LibraryDep = Annotated[Library, Depends(get_library)]
