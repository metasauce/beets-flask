from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TypedDict

from fastapi import APIRouter

from beets_flask.config import get_config
from beets_flask.dir_size import dir_size
from beets_flask.importer.types import BEETS_DB_MULTI_VALUE_DELIMITER
from beets_flask.server.responses import JSONResponse

from ..deps import LibraryDep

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


@stats_router.get("/stats")
async def stats(lib: LibraryDep):
    """Get library statistics."""
    config_dir = get_config().data.directory

    with lib.transaction() as tx:
        album_stats = tx.query(
            "SELECT COUNT(*), COUNT(DISTINCT label), "
            "COUNT(DISTINCT albumartist) FROM albums"
        )
        items_stats = tx.query(
            "SELECT COUNT(*), MAX(added), MAX(mtime), SUM(length) FROM items"
        )

        genre_rows = tx.query("""
            SELECT DISTINCT TRIM(genres) AS genres
            FROM albums
            WHERE genres IS NOT NULL AND TRIM(genres) != ''
        """)
        genres = sorted(
            {
                genre.strip()
                for row in genre_rows
                for genre in row["genres"].split(BEETS_DB_MULTI_VALUE_DELIMITER)
                if genre.strip()
            }
        )

    # A response waits at most two seconds for the du walk. The walk keeps
    # running, so the next request can return the size.
    try:
        async with asyncio.timeout(2):
            size = await dir_size(Path(config_dir))
    except TimeoutError:
        size = None

    ret: LibraryStats = {
        "libraryPath": str(config_dir),
        "items": items_stats[0][0],
        "albums": album_stats[0][0],
        "artists": album_stats[0][2],
        "genres": len(genres),
        "labels": album_stats[0][1],
        "size": size,
        "lastItemAdded": (
            round(items_stats[0][1] * 1000) if items_stats[0][1] is not None else None
        ),
        "lastItemModified": (
            round(items_stats[0][2] * 1000) if items_stats[0][2] is not None else None
        ),
        "runtime": items_stats[0][3] if items_stats[0][3] is not None else 0,
    }

    return JSONResponse(ret)
