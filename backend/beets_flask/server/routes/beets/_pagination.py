"""Keyset pagination over beets models and derived artists."""

from dataclasses import dataclass
from operator import gt, lt
from typing import TYPE_CHECKING, Any, Literal

from beets.dbcore.query import AndQuery
from beets.dbcore.sort import FixedFieldSort, MultipleSort

from beets_flask.importer.types import BeetsAlbum, BeetsItem

from ._query import KeysetQuery, build_filter_query
from ._types import ArtistSortField, Direction

if TYPE_CHECKING:
    from collections.abc import Callable

    from beets_flask.importer.types import BeetsLibrary

    from ._types import ArtistAttributes, Cursor, Sort

_NUMERIC_ARTIST_FIELDS = {ArtistSortField.ALBUM_COUNT, ArtistSortField.ITEM_COUNT}


@dataclass(frozen=True)
class Page[Model]:
    """One keyset-paginated page plus response metadata."""

    data: list[Model]
    total: int
    next_cursor: Cursor | None = None


def _build_page[T](
    cursor: Cursor,
    rows: list[T],
    limit: int,
    total: int,
    anchor: Callable[[T], tuple[Any | None, int | str | None]],
) -> Page[T]:
    """Trim the ``limit + 1`` rows to a page and derive the next cursor."""
    data = rows[:limit]
    next_cursor = None
    if len(rows) > limit:
        value, ident = anchor(data[-1])
        if value is None:
            raise ValueError(f"Cannot paginate on null {cursor.sort.field.value}")
        if ident is None:
            raise ValueError("Cannot paginate on null row id")
        next_cursor = cursor.next(str(value), ident)
    return Page(data, total, next_cursor)


class PaginationAdapter[Model: BeetsItem | BeetsAlbum]:
    """One keyset page of a beets model for a cursor."""

    model_cls: type[Model]
    loader: Literal["items", "albums"]

    def __init__(self, cursor: Cursor) -> None:
        self.cursor = cursor
        self.filter_query = build_filter_query(
            cursor.filter_query, cursor.filter_ids, self.model_cls
        )
        keyset = KeysetQuery(cursor)
        self.query = (
            AndQuery([self.filter_query, keyset]) if self.filter_query else keyset
        )
        asc = cursor.sort.direction == Direction.ASC
        self.sort = MultipleSort(
            [
                FixedFieldSort(f, ascending=asc, case_insensitive=False)
                for f in (cursor.sort.field.value, "id")
            ]
        )

    def fetch(self, lib: BeetsLibrary, limit: int) -> Page[Model]:
        load = getattr(lib, self.loader)
        rows = list(load(self.query, self.sort, limit=limit + 1))
        field = self.cursor.sort.field.value
        return _build_page(
            self.cursor,
            rows,
            limit,
            self.total(lib),
            lambda r: (getattr(r, field, None), r.id),
        )

    def total(self, lib: BeetsLibrary) -> int:
        """Rows matching the filters, ignoring keyset and limit."""
        clause, params = (
            self.filter_query.clause() if self.filter_query else ("1=1", ())
        )
        if clause is None:  # needs Python-side matching
            return len(getattr(lib, self.loader)(self.filter_query))
        with lib.transaction() as tx:
            table = self.model_cls._table
            sql = f"SELECT COUNT(*) FROM {table} WHERE {clause or '1=1'}"
            return tx.query(sql, list(params))[0][0]


class ItemPaginationAdapter(PaginationAdapter[BeetsItem]):
    model_cls, loader = BeetsItem, "items"


class AlbumPaginationAdapter(PaginationAdapter[BeetsAlbum]):
    model_cls, loader = BeetsAlbum, "albums"


class ArtistPaginationAdapter:
    """In-memory keyset pagination; ``last_id`` is the artist name."""

    def __init__(
        self, cursor: Cursor[Sort[ArtistSortField]], records: list[ArtistAttributes]
    ) -> None:
        self.cursor, self.records = cursor, records

    def fetch(self, limit: int) -> Page[ArtistAttributes]:
        c = self.cursor
        field = c.sort.field
        desc = c.sort.direction == Direction.DESC

        def key(r: ArtistAttributes) -> tuple[Any, str]:
            return getattr(r, field.value), r.artist

        records = sorted(self.records, key=key, reverse=desc)
        if c.last_value is not None and c.last_id is not None:
            value = (
                int(c.last_value) if field in _NUMERIC_ARTIST_FIELDS else c.last_value
            )
            op = lt if desc else gt
            records = [r for r in records if op(key(r), (value, str(c.last_id)))]
        return _build_page(c, records[: limit + 1], limit, self.total(), key)

    def total(self) -> int:
        """The total number of artists, independent of the page."""
        return len(self.records)
