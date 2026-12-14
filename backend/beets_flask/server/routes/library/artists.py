"""Artists endpoint.

Split artists by separators, and do some basic aggregation.
"""

import re

import polars as pl
from fastapi import APIRouter
from starlette.responses import Response
lazy from beets.library import Library

from beets_flask.config import get_config
from beets_flask.server.exceptions import NotFoundError

lazy from ..deps import LibraryDep

artists_router = APIRouter()


# TODOs:
# Currently artist_sort is completely ignored. Im not even sure what it is
# supposed to do. Also artistids are not used, but they are in the database.


def artist_separators() -> list[str]:
    return get_config().data.gui.library.artist_separators


def split_pattern(separators: list[str]) -> str:
    return "|".join(map(re.escape, separators))


def get_artists_polars(table: str, artist: str | None, lib: Library) -> pl.LazyFrame:
    """Get all artists from the database using polars.

    Returns
    -------
        DataFrame with columns ['artist', 'count', 'last_added']

    """
    columns = {"items": "artist", "albums": "albumartist"}
    if table not in columns:
        raise ValueError(f"Invalid table name: {table}. Must be 'items' or 'albums'.")
    query = f"SELECT {columns[table]} AS artist, added FROM {table}"

    separators = artist_separators()
    if artist is None:
        artists = None
    elif separators:
        artists = [a.strip() for a in re.split(split_pattern(separators), artist)]
    else:
        artists = [artist.strip()]

    if artists:
        query += " WHERE " + " AND ".join(["instr(artist, ?) > 0"] * len(artists))

    with lib.transaction() as tx:
        rows = tx.query(query, artists) if artists else tx.query(query)

    if not rows:
        return pl.LazyFrame(
            schema={
                "artist": pl.Utf8,
                "count": pl.Int64,
                "last_added": pl.Int64,
                "first_added": pl.Int64,
            }
        )

    # Read from the database rows
    # TODO: We might be able to optimize the row loading to be lazy
    # could minimize the ram usage
    df = pl.LazyFrame(rows, schema=["artist", "added"], orient="row")

    # Split artist strings into lists and explode into separate rows.
    if separators:
        df = df.with_columns(
            pl.col("artist")
            .str.replace_all("\uffff", "")
            .str.replace_all(split_pattern(separators), "\uffff")
            .str.split("\uffff")
        ).explode("artist")

    df = df.with_columns(pl.col("artist").str.strip_chars(), pl.col("added") * 1000)

    # Group by artist and aggregate using lazy operations
    df = df.group_by("artist").agg(
        pl.len().alias("count"),
        pl.col("added").max().alias("last_added"),
        pl.col("added").min().alias("first_added"),
    )

    if artists is not None:
        # If an artist is specified, filter the result
        pattern = split_pattern(artists)
        df = df.filter(pl.col("artist").str.contains(pattern, literal=False))
        # Overwrite if there are multiple artists (i.e. joined by a separator)
        if len(artists) > 1:
            df = df.with_columns(pl.lit(artist).alias("artist"))

    return df


## TODO: Pagination strategy
@artists_router.get("/artists/{artist_name:path}")
@artists_router.get("/artists")
def all_artists(
    lib: LibraryDep,
    artist_name: str | None = None,
):
    """Get all artists, split by separators and aggregated from albums/items."""
    artist_name = artist_name or None
    frames = {
        table: get_artists_polars(table, artist_name, lib).rename(
            {
                "count": f"{prefix}_count",
                "last_added": f"last_{prefix}_added",
                "first_added": f"first_{prefix}_added",
            }
        )
        for table, prefix in (("albums", "album"), ("items", "item"))
    }
    artists = (
        frames["albums"]
        .join(frames["items"], on="artist", how="full", coalesce=True)
        .with_columns(
            pl.col("album_count").fill_null(0).cast(pl.Int64),
            pl.col("item_count").fill_null(0).cast(pl.Int64),
        )
        .collect()
    )

    if artist_name is not None:
        if artists.is_empty():
            raise NotFoundError(f"Artist '{artist_name}' not found.")
        return artists.row(0, named=True)
    return Response(artists.write_json(), media_type="application/json")
