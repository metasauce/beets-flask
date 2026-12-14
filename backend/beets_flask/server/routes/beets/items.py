from fastapi import APIRouter, Request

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


# ----------------------------------- Bulk ----------------------------------- #
