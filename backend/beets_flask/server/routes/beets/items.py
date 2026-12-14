from typing import Annotated, Self
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from beets_flask.importer.types import BeetsItem
from beets_flask.server.exceptions import NotFoundError
from beets_flask.server.routes.beets._pagination import ItemPaginationAdapter
from beets_flask.server.routes.beets._query import build_filter_query
lazy from beets_flask.server.routes.deps import LibraryDep

from ...jsonapi import Document, Links, Meta
from ._types import (
    BulkFilterQueryParams,
    BulkResult,
    Cursor,
    Direction,
    ItemAttributes,
    ItemResource,
    ItemSortField,
    Sort,
)

items_router = APIRouter(prefix="/items", tags=["Items"])


def to_item_resource(item: BeetsItem) -> ItemResource:
    attributes = ItemAttributes(
        title=item.title,
        artist=item.artist,
        # TODO: Add more in controlled way
    )

    # TODO: allow for source plugin adapter specific extraction
    # e.g. if data_source == "musibrainz:"

    return ItemResource(
        type="item",
        id=str(item.id),
        attributes=attributes,
    )


# ---------------------------------- Single ---------------------------------- #


@items_router.get("/{item_id}", response_model=Document[ItemResource])
def get_item(
    item_id: int,
    request: Request,
    lib: LibraryDep,
) -> Document[ItemResource]:
    """Get item.

    Retrieve a single item from the beets library by its id.
    """
    item: BeetsItem | None = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:{item_id!r} not found in beets db.")

    return Document[ItemResource](
        data=to_item_resource(item), links=Links(self=str(request.url))
    )


@items_router.patch("/{item_id}", response_model=Document[ItemResource])
def patch_item(
    item_id: int,
    data: ItemAttributes,
    request: Request,
    lib: LibraryDep,
) -> Document[ItemResource]:
    """Patch item.

    Update the attributes of a single item. The change is written back to the beets
    library and to the metadata of the file (if applicable).

    Attributes that are not present in the body are left unchanged; an
    explicit ``null`` clears the field.
    """
    item: BeetsItem | None = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:{item_id!r} not found in beets db.")

    item.update(data.patch_data())
    item.try_sync(True, False)

    return Document[ItemResource](
        data=to_item_resource(item), links=Links(self=str(request.url))
    )


class DeleteQueryParams(BaseModel):
    delete_file: Annotated[
        bool,
        Field(
            description="Also delete the item's file from disk",
        ),
    ] = False


@items_router.delete("/{item_id}", response_model=Document[ItemResource])
def delete_item(
    item_id: int,
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[DeleteQueryParams, Query()],
) -> Document[ItemResource]:
    """Delete item.

    Delete a single item from the beets library. Use ``delete_file=true`` to also remove
    its file from disk. If the item was the last one of its album, the
    album is removed as well.
    """
    item: BeetsItem | None = lib.get_item(item_id)
    if not item:
        raise NotFoundError(f"Item with beets_id:{item_id!r} not found in beets db.")

    resource = to_item_resource(item)
    item.remove(delete=query_args.delete_file, with_album=True)

    return Document[ItemResource](data=resource, links=Links(self=str(request.url)))


# ----------------------------------- Bulk ----------------------------------- #


class BulkGetQueryParams(BulkFilterQueryParams):
    cursor: Annotated[
        Cursor[Sort[ItemSortField]] | None,
        Field(
            description=(
                "Pagination cursor from the ``links.next`` of a previous response. "
            ),
        ),
        BeforeValidator(
            Cursor[Sort[ItemSortField]].from_string, json_schema_input_type=str
        ),
    ] = None
    sort: Annotated[
        Sort[ItemSortField] | None,
        Field(
            description=(
                "Sort the results by one of: "
                + ", ".join(f"``{name}``" for name in ItemSortField.values())
                + ". Prefix ``-`` for descending or ``+`` "
                "for ascending."
            ),
        ),
        BeforeValidator(Sort[ItemSortField].from_str, json_schema_input_type=str),
    ] = None

    limit: Annotated[
        int,
        Field(description="Page size min 1, max 1000.", ge=1, le=1000),
    ] = 100

    @model_validator(mode="after")
    def _cursor_is_exclusive(self) -> Self:
        """Cursor tokens are self-contained; reject combined filter/sort args."""
        if self.cursor and self.model_fields_set & {
            "filter_query",
            "filter_ids",
            "sort",
        }:
            raise ValueError(
                "cursor cannot be combined with filter_query, filter_ids or sort"
            )
        return self

    def to_cursor(self) -> Cursor[Sort[ItemSortField]]:
        """Derive the page's cursor from the query params.

        Follow-up pages carry a decoded, self-contained ``cursor``; for the first
        page the cursor is built from ``sort`` (default ``-added``) and the
        filters.
        """
        if self.cursor is not None:
            return self.cursor

        # Default: newest first (``-added``).
        sort = self.sort or Sort(field=ItemSortField.ADDED, direction=Direction.DESC)
        return Cursor(
            sort=sort,
            filter_query=self.filter_query,
            filter_ids=self.filter_ids,
        )


@items_router.get("/", response_model=Document[list[ItemResource]])
def get_items(
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[BulkGetQueryParams, Query()],
) -> Document[list[ItemResource]]:
    """Get items (bulk).

    Retrieve beets items filtered query or by ids.

    Use ``filter_query``/``filter_ids`` for the initial request and the self-contained
    ``cursor`` from ``links.next`` for the following pages.

    Cursor and filters are mutually exclusive.
    """
    cursor = query_args.to_cursor()
    limit = query_args.limit

    page = ItemPaginationAdapter(cursor).fetch(lib, limit)
    links = Links(self=str(request.url))
    if page.next_cursor is not None:
        next_params = {
            "cursor": page.next_cursor.to_string(),
            "limit": limit,
        }
        links.next = str(request.url.replace(query=urlencode(next_params)))

    return Document[list[ItemResource]](
        data=[to_item_resource(item) for item in page.data],
        links=links,
        meta=Meta(total=page.total),
    )


@items_router.patch("/", response_model=BulkResult)
def patch_items(
    data: ItemAttributes,
    lib: LibraryDep,
    query_args: Annotated[BulkFilterQueryParams, Query()],
) -> BulkResult:
    """Patch items (bulk).

    Update the attributes of all items matching the given filters. The change is applied
    to the beets library and written to the files' metadata if applicable. Attributes
    that are not present in the body are left unchanged; an explicit ``null`` clears the
    field.
    """

    update_data = data.patch_data()
    query = build_filter_query(
        query_args.filter_query, query_args.filter_ids, BeetsItem
    )

    # Update every matching item in a single transaction
    total = 0
    with lib.transaction():
        for item in lib.items(query):
            item.update(update_data)
            item.try_sync(True, False)
            total += 1

    return BulkResult(meta=Meta(total=total))


class BulkDeleteQueryParams(BulkFilterQueryParams):
    delete_files: Annotated[
        bool,
        Field(
            description="Also delete the item files on disk",
        ),
    ] = False


@items_router.delete("/", response_model=BulkResult)
def delete_items(
    lib: LibraryDep,
    query_args: Annotated[BulkDeleteQueryParams, Query()],
) -> BulkResult:
    """Delete items (bulk).

    Delete all items matching the given filters. The items are removed
    from the library database. Pass ``delete_file=true`` to also remove
    their files from disk. If an item was the last one of its album,
    the album is removed as well.
    """

    query = build_filter_query(
        query_args.filter_query, query_args.filter_ids, BeetsItem
    )

    # Delete every matching item in a single transaction
    total = 0
    with lib.transaction():
        for item in lib.items(query):
            item.remove(delete=query_args.delete_files)
            total += 1

    return BulkResult(meta=Meta(total=total))
