import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, ClassVar
from urllib.parse import urlencode

from cachetools import TTLCache, cached
from fastapi import APIRouter, Query, Request
from pydantic import BeforeValidator, Field
lazy from beets.library import Library

from beets_flask.config import get_config
from beets_flask.importer.types import BEETS_DB_MULTI_VALUE_DELIMITER
from beets_flask.server.exceptions import NotFoundError
from beets_flask.server.routes.beets._pagination import ArtistPaginationAdapter
lazy from beets_flask.server.routes.deps import LibraryDep

from ...jsonapi import Document, Links, Meta
from ._types import (
    ArtistAttributes,
    ArtistResource,
    ArtistSortField,
    Cursor,
    CursorQueryParams,
    Direction,
    Sort,
)

artists_router = APIRouter(prefix="/artists", tags=["Artists"])


def artist_separators() -> list[str]:
    """The configured separators that split artist strings into artists."""
    return get_config().data.gui.library.artist_separators


def _split_multivalue(value: str, separators: list[str]) -> list[str]:
    """Split a string into multiple values using a list of separators.

    Beets stores multiple values in MultiValueFields using the DB_MULTI_VALUE_DELIMITER.
    Sadly artist and albumartist are not migrated to this standard yet (as beets 2.14).
    """

    # I benchmarked this, a single str.replace is more performant than using regex
    # here! Or even numpy char vectorization. This holds for len(seperators) < 5
    for separator in separators:
        value = value.replace(separator, BEETS_DB_MULTI_VALUE_DELIMITER)

    return [
        name.strip()
        for name in value.split(BEETS_DB_MULTI_VALUE_DELIMITER)
        if name.strip()
    ]


def _to_datetime(added: float) -> datetime | None:
    """Convert beets' unix-seconds ``added`` value to a datetime."""
    return datetime.fromtimestamp(added, tz=UTC) if math.isfinite(added) else None


@dataclass
class _ArtistStats:
    """Running totals of one artist, split into items and albums."""

    item_count: int = 0
    album_count: int = 0
    first_item_added: float = math.inf
    last_item_added: float = -math.inf
    first_album_added: float = math.inf
    last_album_added: float = -math.inf


def _aggregate(
    artist: str | None, separators: list[str], lib: Library
) -> dict[str, ArtistAttributes]:
    """Aggregate the artists of the library (the uncached core of :func:`artists`)."""
    stats: dict[str, _ArtistStats] = {}

    with lib.transaction() as tx:
        rows = tx.query(
            # 0 = item, 1 = album; the artist filter is optional
            """
            SELECT kind, artist, artists, added
            FROM (
                SELECT 0 AS kind, artist, artists, added
                FROM items
                UNION ALL
                SELECT 1 AS kind, albumartist AS artist,
                       albumartists AS artists, added
                FROM albums
            )
            WHERE ? IS NULL OR instr(artist, ?) > 0 OR instr(artists, ?) > 0
        """,
            (artist, artist, artist),
        )

    for row in rows:
        # NaN for rows without a timestamp; min/max ignore it.
        added = row["added"] or math.nan
        # Prefer to use the multi-value field, but fall back to the scalar field if
        # empty.
        value = row["artists"] or row["artist"] or ""
        is_album = row["kind"] == 1

        for name in _split_multivalue(value, separators):
            entry = stats.get(name)
            if entry is None:
                entry = stats[name] = _ArtistStats()

            if is_album:
                entry.album_count += 1
                entry.first_album_added = min(entry.first_album_added, added)
                entry.last_album_added = max(entry.last_album_added, added)
            else:
                entry.item_count += 1
                entry.first_item_added = min(entry.first_item_added, added)
                entry.last_item_added = max(entry.last_item_added, added)

    return {
        name: ArtistAttributes(
            artist=name,
            item_count=entry.item_count,
            album_count=entry.album_count,
            first_item_added=_to_datetime(entry.first_item_added),
            last_item_added=_to_datetime(entry.last_item_added),
            first_album_added=_to_datetime(entry.first_album_added),
            last_album_added=_to_datetime(entry.last_album_added),
        )
        for name, entry in stats.items()
    }


def _artists_cache_key(lib: Library) -> tuple[object, ...]:
    """Cache key of the full aggregation: library state + separators."""
    try:
        stat = lib.path.stat()
    except OSError:
        stat = None
    return (
        str(lib.path),
        stat.st_mtime_ns if stat else None,
        stat.st_size if stat else None,
        tuple(artist_separators()),
    )


@cached(cache=TTLCache(maxsize=8, ttl=60), key=_artists_cache_key, info=True)
def _all_artists(lib: Library) -> dict[str, ArtistAttributes]:
    """The cached library-wide aggregation (see :func:`artists`)."""
    return _aggregate(None, artist_separators(), lib)


def artists(artist: str | None, lib: Library) -> dict[str, ArtistAttributes]:
    """All artists of the library with aggregated item/album counts.

    Artists are not a beets entity: the multi-value ``artists`` and
    ``albumartists`` fields are split on beets' built-in delimiter, falling
    back to the scalar ``artist``/``albumartist`` fields and the configured
    separators. The matching items and albums are aggregated per artist.

    The library-wide list is cached per library state and separators, so the
    following pages of a paginated request do not re-aggregate it. A single
    artist is queried directly instead, so a cold lookup stays cheap.

    Pass ``artist`` to only aggregate the rows of that artist.
    """
    if artist is not None:
        return _aggregate(artist, artist_separators(), lib)
    return _all_artists(lib)


def to_artist_resource(attributes: ArtistAttributes) -> ArtistResource:
    """Wrap aggregated artist attributes into a resource."""
    return ArtistResource(type="artist", id=attributes.artist, attributes=attributes)


# ----------------------------------- Bulk ----------------------------------- #


class BulkGetQueryParams(CursorQueryParams):
    """Query params of the artists bulk endpoint.

    ``cursor`` is mutually exclusive with ``sort``; follow-up pages only
    need the self-contained cursor (plus an optional ``limit``).
    """

    cursor: Annotated[
        Cursor[Sort[ArtistSortField]] | None,
        Field(
            description=(
                "Pagination cursor from the ``links.next`` of a previous "
                "response. The cursor is self-contained: it encodes the sort "
                "of the original request, so the following pages only need "
                "the cursor (plus an optional ``limit``). Cannot be combined "
                "with ``sort``."
            ),
        ),
        BeforeValidator(
            Cursor[Sort[ArtistSortField]].from_string, json_schema_input_type=str
        ),
    ] = None
    sort: Annotated[
        Sort[ArtistSortField] | None,
        Field(
            description=(
                "Sort the results by one of: "
                + ", ".join(f"``{name}``" for name in ArtistSortField.values())
                + ". Prefix ``-`` for descending or ``+`` for ascending "
                "(default ``artist``)."
            ),
        ),
        BeforeValidator(Sort[ArtistSortField].from_str, json_schema_input_type=str),
    ] = None

    default_sort: ClassVar[Sort[ArtistSortField]] = Sort[ArtistSortField](
        field=ArtistSortField.ARTIST, direction=Direction.ASC
    )


@artists_router.get("/", response_model=Document[list[ArtistResource]])
def get_artists(
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[BulkGetQueryParams, Query()],
) -> Document[list[ArtistResource]]:
    """Get artists (bulk).

    Retrieve all artists of the beets library, sorted and paginated. Use
    the self-contained ``cursor`` from ``links.next`` for the following
    pages; cursor and sort are mutually exclusive.

    E.g. the 50 artists with the most items:
    ``GET /api_v1/beets/artists/?sort=-item_count&limit=50``
    """
    cursor = query_args.to_cursor()
    limit = query_args.limit

    page = ArtistPaginationAdapter(cursor, list(artists(None, lib).values())).fetch(
        limit
    )

    links = Links(self=str(request.url))
    if page.next_cursor is not None:
        next_params = {
            "cursor": page.next_cursor.to_string(),
            "limit": limit,
        }
        links.next = str(request.url.replace(query=urlencode(next_params)))

    return Document[list[ArtistResource]](
        data=[to_artist_resource(row) for row in page.data],
        links=links,
        meta=Meta(total=page.total),
    )


# ---------------------------------- Single ---------------------------------- #


@artists_router.get("/{artist_name:path}", response_model=Document[ArtistResource])
def get_artist(
    artist_name: str,
    request: Request,
    lib: LibraryDep,
) -> Document[ArtistResource]:
    """Get artist.

    Retrieve a single artist by name. Artists are not a beets entity, but
    are derived from the items and albums of the library: an artist is
    identified by its (split) name.
    """
    attributes = artists(artist_name, lib).get(artist_name)
    if attributes is None:
        raise NotFoundError(f"Artist {artist_name!r} not found in beets db.")

    return Document[ArtistResource](
        data=to_artist_resource(attributes),
        links=Links(self=str(request.url)),
    )
