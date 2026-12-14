from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TypedDict

from beets.ui import _open_library
from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from beets_flask.config import get_config
from beets_flask.dir_size import dir_size
from beets_flask.importer.types import BEETS_DB_MULTI_VALUE_DELIMITER

stats_router = APIRouter()

__all__ = ["stats_router"]


class LibraryStats(TypedDict):
    libraryPath: str
    items: int  # Num Tracks and stuff / num Files
    albums: int  # Num Albums
    artists: int  # Num Artists
    genres: int  # Num Genres
    labels: int  # Num Labels

    size: int | None  # bytes of the library folder, None while unknown
    lastItemAdded: int | None  # UTC timestamp
    lastItemModified: int | None  # UTC timestamp
    runtime: int  # seconds


def _query_library_stats(library_path: str) -> LibraryStats:
    """Query Beets and return detached scalar values from a worker thread."""
    # The request-scoped library is not passed across threads; Beets connections
    # are per-thread, so this worker owns and closes its library itself.
    lib = _open_library(get_config().beets_config)
    try:
        with lib.transaction() as tx:
            albums = tx.query(
                "SELECT COUNT(*), COUNT(DISTINCT label), "
                "COUNT(DISTINCT albumartist) FROM albums"
            )[0]
            items = tx.query(
                "SELECT COUNT(*), MAX(added), MAX(mtime), SUM(length) FROM items"
            )[0]
            genre_rows = tx.query("""
                SELECT DISTINCT TRIM(genres) AS genres
                FROM albums
                WHERE genres IS NOT NULL AND TRIM(genres) != ''
            """)
            genres = {
                genre.strip()
                for row in genre_rows
                for genre in row["genres"].split(BEETS_DB_MULTI_VALUE_DELIMITER)
                if genre.strip()
            }
            return LibraryStats(
                libraryPath=library_path,
                items=items[0],
                albums=albums[0],
                artists=albums[2],
                genres=len(genres),
                labels=albums[1],
                size=None,
                lastItemAdded=round(items[1] * 1000) if items[1] is not None else None,
                lastItemModified=(
                    round(items[2] * 1000) if items[2] is not None else None
                ),
                runtime=items[3] or 0,
            )
    finally:
        lib._close()


@stats_router.get("/stats")
async def stats():
    """Get library statistics."""
    config_dir = get_config().data.directory
    library_stats = await run_in_threadpool(_query_library_stats, str(config_dir))

    # A response waits at most two seconds for the du walk. The walk keeps
    # running, so the next request can return the size.
    try:
        async with asyncio.timeout(2):
            library_stats["size"] = await dir_size(Path(config_dir))
    except TimeoutError:
        pass
    return library_stats
