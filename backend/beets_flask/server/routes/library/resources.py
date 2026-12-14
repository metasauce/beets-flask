"""Set update and delete methods for the beets library models.

Adapted from the official beets web interface
"""

from __future__ import annotations

import base64
import datetime
import json
import os
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Annotated,
    Any,
    Literal,
    NotRequired,
    TypedDict,
    cast,
)

from beets import util as beets_util
from beets.dbcore import Model, Query
from beets.dbcore.sort import Sort
from beets.library import Album, Item, Library, parse_query_string
from fastapi import APIRouter, Depends, Request

from beets_flask.config import get_config
from beets_flask.logger import log
from beets_flask.server.exceptions import InvalidUsageError, NotFoundError

from ..deps import LibraryDep

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence


resource_router = APIRouter()


@dataclass
class PageQuery:
    """Query parameters for the paginated library listings."""

    cursor: str | None = None
    order_by: str = "added"
    order_dir: str = "DESC"
    n_items: int = 50


def _page_query(
    request: Request,
    cursor: str | None = None,
    order_by: str = "added",
    order_dir: str = "DESC",
    n_items: int = 50,
) -> PageQuery:
    unexpected = set(request.query_params) - {
        "cursor",
        "order_by",
        "order_dir",
        "n_items",
    }
    if unexpected:
        raise InvalidUsageError(
            "Unexpected query parameters: " + ", ".join(sorted(unexpected))
        )
    return PageQuery(cursor, order_by, order_dir, n_items)


PageDep = Annotated[PageQuery, Depends(_page_query)]


def _page(
    request: Request,
    lib: Library,
    fetch: Callable[..., Sequence[Item | Album]],
    model: type[Item] | type[Album],
    query: str,
    key: str,
    page: PageQuery,
    table: Literal["albums", "items"] = "albums",
) -> dict[str, Any]:
    """Page through ``model`` matching ``query``, returning a page and a cursor."""
    log.debug(f"{key} query: {query}")
    try:
        cursor = Cursor.from_string(page.cursor) if page.cursor else None
    except ValueError as exc:
        raise InvalidUsageError(str(exc)) from exc
    if cursor is None:
        cursor = Cursor(
            order_by_column=page.order_by,
            order_by_direction=page.order_dir,
            last_order_by_value=None,
            last_id=None,
        )

    paginated_query = PaginatedQuery(
        cursor=cursor,
        sub_query=parse_query_string(query, model),
        n_items=page.n_items,
        table=table,
    )
    entities = list(fetch(paginated_query, paginated_query))

    next_url: str | None = None
    total = paginated_query.total(lib)
    if len(entities) == page.n_items and entities:
        last = entities[-1]
        cursor.last_order_by_value = str(getattr(last, cursor.order_by_column, None))
        cursor.last_id = str(last.id)
        next_url = (
            f"{request.url.path}?cursor={cursor.to_string()}&n_items={page.n_items}"
        )

    return {
        key: [_rep(entity, expand=False, minimal=True) for entity in entities],
        "next": next_url,
        "total": total,
    }


def _delete(entity: Item | Album, request: Request) -> dict[str, bool]:
    """Delete one entity, with its files when ``?delete`` is set."""
    delete_entities([entity], request.query_params.get("delete") is not None)
    return {"deleted": True}


def _by_artist(
    request: Request,
    lib: Library,
    artist_name: str,
    table: Literal["albums", "items"],
    column: str,
    get: Callable[[int], Item | Album | None],
) -> list[Any]:
    """Every entity of ``table`` whose ``column`` contains the artist."""
    log.debug(f"{table} query for artist '{artist_name}'")
    with lib.transaction() as tx:
        rows = tx.query(
            f"SELECT id FROM {table} WHERE instr({column}, ?) > 0", (artist_name,)
        )

    expanded = request.query_params.get("expand") is not None
    minimal = request.query_params.get("minimal") is not None
    return [_rep(get(row[0]), expand=expanded, minimal=minimal) for row in rows]


def _resource_response(request: Request, entity: Item | Album) -> Any:
    """Serialize one resource, honouring the ``expand`` and ``minimal`` flags."""
    return _rep(
        entity,
        request.query_params.get("expand") is not None,
        request.query_params.get("minimal") is not None,
    )


def _get_album(album_id: int, lib: Library) -> Album:
    album = lib.get_album(album_id)
    if not album:
        raise NotFoundError(f"Album with beets_id:'{album_id}' not found in beets db.")
    return album


def _get_item(item_id: int, lib: Library) -> Item:
    item = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:'{item_id}' not found in beets db.")
    return item


# ---------------------------------- Albums ---------------------------------- #


@resource_router.get("/album/{id:int}")
def album_get(
    id: int,
    request: Request,
    lib: LibraryDep,
):
    return _resource_response(request, _get_album(id, lib))


@resource_router.delete("/album/{id:int}")
def album_delete(id: int, request: Request, lib: LibraryDep):
    return _delete(_get_album(id, lib), request)


@resource_router.patch("/album/{id:int}")
def album_patch(
    id: int,
    request: Request,
    payload: dict[str, Any],
    lib: LibraryDep,
):
    updated = update_entities([_get_album(id, lib)], payload)[0]
    return _resource_response(request, updated)


@resource_router.get("/album/bf_id/{bf_id}")
def album_by_bf_id(
    bf_id: str,
    request: Request,
    lib: LibraryDep,
):
    """Get album by beets flask import id.

    Only works if album was imported with beets flask.
    """
    albums = lib.albums(f"gui_import_id:{bf_id}")
    if len(albums) == 0:
        raise NotFoundError(
            f"Album with gui_import_id:'{bf_id}' not found in beets db."
        )

    if len(albums) > 1:
        log.warning(
            f"Multiple albums with gui_import_id:'{bf_id}' found in beets db. "
            f"Returning first one."
        )
    return _resource_response(request, albums[0])


@resource_router.get("/albums")
@resource_router.get("/albums/{query:path}")
def all_albums(request: Request, lib: LibraryDep, page: PageDep, query: str = ""):
    """Get all albums in the library, optionally filtered by a beets query."""
    return _page(request, lib, lib.albums, Album, query, "albums", page)


# Artists are handled slightly differently, as they are not a beets model but can be
# derived from the items.
@resource_router.get("/artist/{artist_name:path}/albums")
def albums_by_artist(request: Request, artist_name: str, lib: LibraryDep):
    """Get all albums of an artist."""
    return _by_artist(request, lib, artist_name, "albums", "albumartist", lib.get_album)


# ----------------------------------- Items ---------------------------------- #


@resource_router.get("/item/{id:int}")
def item_get(
    id: int,
    request: Request,
    lib: LibraryDep,
):
    return _resource_response(request, _get_item(id, lib))


@resource_router.delete("/item/{id:int}")
def item_delete(id: int, request: Request, lib: LibraryDep):
    return _delete(_get_item(id, lib), request)


@resource_router.patch("/item/{id:int}")
def item_patch(
    id: int,
    request: Request,
    payload: dict[str, Any],
    lib: LibraryDep,
):
    updated = update_entities([_get_item(id, lib)], payload)[0]
    return _resource_response(request, updated)


@resource_router.get("/items")
@resource_router.get("/items/{query:path}")
def all_items(request: Request, lib: LibraryDep, page: PageDep, query: str = ""):
    """Get all items in the library, optionally filtered by a beets query."""
    return _page(request, lib, lib.items, Item, query, "items", page, table="items")


# Items by artist are handled slightly differently, as they are not a beets
# model but can be derived from the items.
@resource_router.get("/artist/{artist_name:path}/items")
def items_by_artist(request: Request, artist_name: str, lib: LibraryDep):
    """Get all items of an artist."""
    return _by_artist(request, lib, artist_name, "items", "artist", lib.get_item)


# ----------------------------------- Util ----------------------------------- #


def delete_entities(entities: Sequence[Item | Album], delete_files=False) -> None:
    """Helper function to delete entities."""
    if get_config().data.gui.library.readonly:
        raise ValueError("Library is read-only")

    # Remove
    [entity.remove(delete=delete_files) for entity in entities]


def update_entities[T: Item | Album](entities: Sequence[T], data: dict) -> Sequence[T]:
    """Helper function to update entities."""
    if get_config().data.gui.library.readonly:
        raise ValueError("Library is read-only")

    # Update
    for entity in entities:
        entity.update(data)
        entity.try_sync(True, False)

    return entities


@dataclass
class Cursor:
    """Cursor for paginated queries."""

    order_by_column: str
    order_by_direction: str
    last_order_by_value: str | None
    last_id: str | None

    def to_string(self) -> str:
        """Convert the cursor to a string representation."""
        return (
            json.dumps(
                {
                    "c": self.order_by_column,
                    "d": self.order_by_direction,
                    "v": self.last_order_by_value,
                    "i": self.last_id,
                }
            )
            .encode()
            .hex()
        )

    @staticmethod
    def from_string(s: str) -> Cursor:
        """Create a cursor from a string representation."""
        try:
            d = json.loads(bytes.fromhex(s).decode("utf-8"))
            return Cursor(d["c"], d["d"], d.get("v"), d.get("i"))
        except Exception as exc:
            raise ValueError(f"Invalid cursor string: {s}") from exc

    def causes(self) -> tuple[str, Sequence[Any]]:
        """SQL predicate and values for keyset pagination."""
        if not self.last_order_by_value or not self.last_id:
            return "1=1", ()
        if self.order_by_direction not in {"ASC", "DESC"}:
            raise ValueError(
                f"Invalid order_by_direction: {self.order_by_direction}. "
                "Must be 'ASC' or 'DESC'."
            )

        eq_sign = ">" if self.order_by_direction == "ASC" else "<"
        return (
            (
                f"({self.order_by_column} {eq_sign} ?) OR "
                f"({self.order_by_column} = ? AND id {eq_sign} ?)"
            ),
            (self.last_order_by_value, self.last_order_by_value, self.last_id),
        )

    def order_by_clause(self) -> str:
        """Return the order by clause for the query."""
        return (
            f"{self.order_by_column} {self.order_by_direction}, "
            f"id {self.order_by_direction}"
        )


class PaginatedQuery(Query, Sort):
    # Number of items to return per page.
    n_items: int

    # Current position in the query.
    cursor: Cursor

    _sub_query: tuple[Query, Sort] | None

    table: Literal["albums", "items"]

    def __init__(
        self,
        cursor: Cursor,
        sub_query: tuple[Query, Sort],
        n_items=50,
        table: Literal["albums", "items"] = "albums",
    ) -> None:
        super().__init__()
        self.n_items = n_items
        self.cursor = cursor
        self._sub_query = sub_query
        self.table = table

    def _sub_clause(self) -> tuple[str | None, Sequence[Any]]:
        if self._sub_query:
            return self._sub_query[0].clause()
        return "1=1", ()

    def clause(self) -> tuple[str | None, Sequence[Any]]:
        """Return the SQL clause and values for the query."""
        cs, vs = self._sub_clause()
        cc, cv = self.cursor.causes()
        return f"({cs}) AND ({cc})", list(vs) + list(cv)

    def order_clause(self) -> str:
        """Order by the cursor column and id, limited to the page size."""
        return f"{self.cursor.order_by_clause()} LIMIT {self.n_items}"

    def match(self, obj: Model) -> bool:  # type: ignore
        return isinstance(obj, (Item, Album))

    def total(self, lib: Library) -> int:
        """Return the total number of items in the query."""
        cs, vs = self._sub_clause()
        with lib.transaction() as tx:
            count = tx.query(f"SELECT COUNT(*) FROM {self.table} WHERE {cs}", vs)[0][0]
        return count


# -------------------- Helper for formatting beets models -------------------- #


class ItemResponseMinimal(TypedDict):
    """Type definition for the minimal response for item."""

    # Unique identifier for the item in the beets library
    id: int
    # Name of the item
    name: str
    # Full path to the item on disk
    path: str
    # Primary artist for the item
    artist: str
    # Year the item was published
    year: int

    # Name, id and the primary artist
    # for the associated album
    album: str
    albumartist: str
    album_id: int

    # ISRC code for the item
    isrc: NotRequired[str]

    size: int


class ItemResponse(ItemResponseMinimal):
    """Type definition for the full item response.

    Might not be 100% accurate as plugins may add additional fields. We
    atleast type all field that are used in the frontend.
    """

    # The genres of the album, empty if none
    genres: list[str]

    # The label in which the item was published
    label: str

    # Technical details about the item
    samplerate: int
    bitrate: int
    bpm: int
    bitdepth: int
    channels: int
    format: str
    encoder_info: str
    encoder_settings: str
    initial_key: str
    length: float

    # Album specifics
    track: int
    tracktotal: int

    # Library specific
    added: float

    # Catalog number
    catalognum: str

    # The source of the item, e.g. CD, Vinyl, Digital
    sources: list[ItemSource]


class ItemSource(TypedDict):
    source: str
    track_id: str
    album_id: NotRequired[str]
    artist_id: NotRequired[str]

    extra: NotRequired[dict[str, str | list[str]]]


source_prefixes = ["mb", "spotify", "tidal", "discogs"]


def _extract_sources(
    entity: Item | Album,
    keys: list[str],
    primary: str,
    optional: tuple[str, ...],
    copy_mb_fields: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Split plugin-prefixed fields into per-source dicts and leftover keys."""
    sources: list[dict[str, Any]] = []
    remaining = list(keys)
    for prefix in source_prefixes:
        prefixed = [k for k in remaining if k.startswith(f"{prefix}_")]
        source_id, source_key = __get_id(entity, prefix, primary)
        if not source_id:
            continue
        source: dict[str, Any] = {"source": prefix, f"{primary}_id": source_id}
        id_keys = {source_key}
        for field in optional:
            value, key = __get_id(entity, prefix, field)
            if value:
                source[f"{field}_id"] = value
            id_keys.add(key)
        extras = {
            __normalize_id_key(prefix, k): entity[k]
            for k in prefixed
            if k not in id_keys and not __is_empty(entity[k])
        }
        if extras:
            source["extra"] = extras
        sources.append(source)
        remaining = [k for k in remaining if k not in prefixed]

    mb_source = next((s for s in sources if s["source"] == "mb"), None)
    if mb_source and len(sources) > 1:
        for source in sources:
            if (
                source["source"] != "mb"
                and source[f"{primary}_id"] == mb_source[f"{primary}_id"]
            ):
                if copy_mb_fields:
                    for key, value in mb_source.items():
                        source.setdefault(key, value)
                sources = [s for s in sources if s["source"] != "mb"]
                break
    return sources, remaining


def _serialize_entity(entity: Item | Album, keys: list[str]) -> dict[str, Any]:
    """Copy non-empty entity fields into a JSON-friendly dict."""
    out: dict[str, Any] = {}
    name = entity.title if isinstance(entity, Item) else entity.album
    for key in keys:
        value = name if key == "name" else entity[key]
        if key == "path":
            value = beets_util.displayable_path(value)
        if isinstance(value, bytes):
            value = base64.b64encode(value).decode("ascii")
        if __is_empty(value):
            continue
        if key == "added" and isinstance(entity, Album):
            value = datetime.datetime.fromtimestamp(float(value))
        out[key] = value
    return out


def _repr_item(item: Item | None, minimal=False) -> ItemResponse | ItemResponseMinimal:
    if not item:
        raise NotFoundError("Item not found")

    sources: list[Any] = []
    if minimal:
        keys = [
            "id",
            "name",
            "artist",
            "albumartist",
            "album",
            "album_id",
            "year",
            "isrc",
        ]
    else:
        keys = [k for k in item.keys(computed=True) if k != "filesize"] + ["name"]
        sources, keys = _extract_sources(
            item, keys, "track", ("album", "artist"), copy_mb_fields=True
        )

    out = _serialize_entity(item, keys)
    if not minimal:
        out["sources"] = sources
    try:
        out["size"] = os.path.getsize(beets_util.syspath(path=item.path))
    except OSError:
        out["size"] = 0
    return cast(ItemResponse | ItemResponseMinimal, out)


class AlbumResponseMinimal(TypedDict):
    """Type definition for the minimal response for album."""

    # Unique identifier for the album in the beets library
    id: int
    # Name of the album
    name: str
    # Primary artist for the album
    albumartist: str
    # Year the album was published
    year: int
    # Date the album was added to the library
    added: datetime.datetime


class AlbumResponseMinimalExpanded(AlbumResponseMinimal):
    items: list[ItemResponseMinimal]

    gui_import_id: NotRequired[str]
    gui_import_date: NotRequired[str]

    # Not sure if these are always set
    albumtype: NotRequired[str]


class AlbumResponse(AlbumResponseMinimal):
    """Type definition for the full album response.

    Might not be 100% accurate as plugins may add additional fields. We
    atleast type all field that are used in the frontend.
    """

    # The genres of the album, empty if none
    genres: list[str]

    # The label in which the album was published
    label: str

    # The data source of the album metadata
    sources: list[AlbumSource]


class AlbumResponseExpanded(AlbumResponse):
    items: list[ItemResponse]

    gui_import_id: NotRequired[str]
    gui_import_date: NotRequired[str]

    # Not sure if these are always set
    albumtype: NotRequired[str]


class AlbumSource(TypedDict):
    source: str
    album_id: str
    artist_id: NotRequired[str]

    extra: NotRequired[dict[str, str]]


def _rep_album(
    album: Album, expand=False, minimal=False
) -> AlbumResponse | AlbumResponseMinimal:
    """Get a flat JSON-ish representation of a beets Album."""
    sources: list[Any] = []
    if minimal:
        keys = ["id", "name", "albumartist", "year", "added"]
    else:
        keys = [*list(album.keys()), "name"]
        sources, keys = _extract_sources(album, keys, "album", ("artist",))

    out = _serialize_entity(album, keys)
    if not minimal:
        out["sources"] = sources
    if expand:
        out["items"] = [_repr_item(item, minimal) for item in album.items()]
    return cast(AlbumResponse | AlbumResponseMinimal, out)


def _rep(entity: Item | Album | None, expand=False, minimal=False):
    """Get a flat JSON-ish representation of a beets Item/Album."""
    if not entity:
        raise NotFoundError("Entity not found")
    if isinstance(entity, Item):
        return _repr_item(entity, minimal)
    if isinstance(entity, Album):
        return _rep_album(entity, expand, minimal)
    raise ValueError(f"Unknown entity type: {type(entity)}")


def __is_empty(value: object, zero_empty: bool = True) -> bool:
    """Check if a value should be omitted from a response."""
    return (
        value is None
        or value == ""
        or (isinstance(value, str) and value.isspace())
        or (isinstance(value, list) and not value)
        or (zero_empty and isinstance(value, int) and value == 0)
    )


def __get_id(
    item: Item | Album, source: str, kind: str
) -> tuple[str | None, str | None]:
    """Find a source id in either of beets' id field spellings."""
    for key in (f"{source}_{kind}_id", f"{source}_{kind}id"):
        if value := item.get(key):
            return value, key
    return None, None


def __normalize_id_key(prefix: str, key: str) -> str:
    """Normalize a plugin field name, dropping its prefix."""
    return key.replace("id", "_id").replace(prefix + "_", "")
