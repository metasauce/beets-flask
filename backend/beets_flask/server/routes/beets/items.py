from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from beets_flask.server.exceptions import NotFoundError
lazy from beets_flask.importer.types import BeetsItem
lazy from beets_flask.server.routes.deps import LibraryDep

from ...jsonapi import Document, Links
from ._types import (
    ItemAttributes,
    ItemResource,
)

items_router = APIRouter(prefix="/items")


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
