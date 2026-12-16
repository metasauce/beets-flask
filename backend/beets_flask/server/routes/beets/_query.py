"""Beets query helpers for the keyset-paginated bulk endpoints."""

from operator import gt, lt
from typing import Any
lazy from collections.abc import Sequence

from beets.dbcore.query import AndQuery, InQuery, Query
from beets.library import LibModel, parse_query_string

from beets_flask.server.exceptions import InvalidUsageError

from ._types import Direction
lazy from ._types import Cursor


def build_filter_query(
    filter_query: str | None,
    filter_ids: Sequence[int] | None,
    model_cls: type[LibModel],
) -> Query | None:
    """AND together a beets query string and explicit ids; None if neither.

    An empty ``filter_ids`` counts as "no id filter". Any sort term in
    ``filter_query`` is ignored.
    """
    filters: list[Query] = []
    if filter_query:
        try:
            query, _ = parse_query_string(filter_query, model_cls)
        except ValueError as exc:
            raise InvalidUsageError(f"Invalid filter_query: {exc}") from exc
        filters.append(query)
    if filter_ids:
        filters.append(InQuery("id", list(filter_ids)))
    return AndQuery(filters) if filters else None


def build_write_filter_query(
    filter_query: str | None,
    filter_ids: Sequence[int] | None,
    model_cls: type[LibModel],
) -> Query:
    """The filter of a bulk write; an unfiltered write is rejected.

    Without a filter the bulk write would apply to the whole library.
    """
    query = build_filter_query(filter_query, filter_ids, model_cls)
    if query is None:
        raise InvalidUsageError("Bulk writes require filter_query or filter_ids")
    return query


class KeysetQuery(Query):
    """Keyset predicate for a cursor: rows strictly after the anchor."""

    def __init__(self, cursor: Cursor) -> None:
        self.cursor = cursor
        self._anchored = cursor.last_value is not None and cursor.last_id is not None

    def clause(self) -> tuple[str | None, Sequence[Any]]:
        if not self._anchored:
            return "1=1", ()
        c = self.cursor
        op = "<" if c.sort.direction == Direction.DESC else ">"
        f = c.sort.field.value
        return (
            f"(({f} {op} ?) OR ({f} = ? AND id {op} ?))",
            (c.last_value, c.last_value, c.last_id),
        )

    def match(self, obj: Any) -> bool:
        """Python fallback for when a sibling query has no SQL clause."""
        if not self._anchored:
            return True
        c, f = self.cursor, self.cursor.sort.field.value
        anchor = (
            obj._type(f).from_sql(c.last_value),
            obj._type("id").from_sql(c.last_id),
        )
        op = lt if c.sort.direction == Direction.DESC else gt
        return op((obj.get(f), obj.id), anchor)
