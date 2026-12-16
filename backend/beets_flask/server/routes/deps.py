"""Dependencies shared by the FastAPI route handlers."""

from typing import Annotated
lazy from collections.abc import Iterator

from beets.library import Library
from beets.ui import _open_library
from fastapi import Depends
from sqlalchemy.orm import Session

from beets_flask.config import get_config
from beets_flask.database import db_session_factory
from beets_flask.server.exceptions import InvalidUsageError


def get_library() -> Iterator[Library]:
    """Open the beets library once per request and close its thread-local DB."""
    lib = _open_library(get_config().beets_config)
    try:
        yield lib
    finally:
        lib._close()


def require_writable_library() -> None:
    """Reject write requests while the library is configured read-only."""
    if get_config().data.gui.library.readonly:
        raise InvalidUsageError("Library is read-only")


def get_db_session() -> Iterator[Session]:
    """Yield a database session that commits on return and rolls back on error."""
    with db_session_factory() as session:
        yield session


DBSessionDep = Annotated[Session, Depends(get_db_session)]
"""Database session of this request, committed when the handler returns."""

LibraryDep = Annotated[Library, Depends(get_library)]
"""Beets library of this instance, opened once per request."""

WritableLibraryDep = Annotated[None, Depends(require_writable_library)]
"""Dependency of the write endpoints; rejects a read-only library."""
