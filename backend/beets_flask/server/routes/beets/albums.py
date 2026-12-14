from typing import Annotated, Literal
lazy from collections.abc import Iterable

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from beets_flask.server.exceptions import NotFoundError
lazy from beets_flask.importer.types import BeetsAlbum, BeetsItem
lazy from beets_flask.server.routes.deps import LibraryDep

from ...jsonapi import (
    DocumentWithIncluded,
    Links,
    Relationship,
    ResourceIdentifier,
)
from ._types import (
    AlbumAttributes,
    AlbumRelationships,
    AlbumResource,
    ItemResource,
)
from .items import to_item_resource

albums_router = APIRouter(prefix="/albums")


def to_album_resource(album: BeetsAlbum, items: Iterable[BeetsItem]) -> AlbumResource:
    attributes = AlbumAttributes(
        album=album.album,
        albumartist=album.albumartist,
        year=album.year,
        # TODO: Add more in controlled way
    )

    # TODO: allow for source plugin adapter specific extraction
    # if data_source == "musibrainz:"

    return AlbumResource(
        type="album",
        id=str(album.id),
        attributes=attributes,
        relationships=AlbumRelationships(
            items=Relationship[Literal["item"]](
                data=[
                    ResourceIdentifier[Literal["item"]](type="item", id=str(item.id))
                    for item in items
                ]
            )
        ),
    )


# ---------------------------------- Single ---------------------------------- #


class GetQueryParams(BaseModel):
    include: Annotated[
        Literal["items"] | None,
        Field(
            description="The album's items are included in the ``included`` "
            "section of the response"
        ),
    ] = None


@albums_router.get(
    "/{album_id}", response_model=DocumentWithIncluded[AlbumResource, ItemResource]
)
def get_album(
    album_id: int,
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[GetQueryParams, Query()],
) -> DocumentWithIncluded[AlbumResource, ItemResource]:
    """Get album.

    Retrieve a single album from the beets library by its id.
    """
    album: BeetsAlbum | None = lib.get_album(album_id)
    if not album:
        raise NotFoundError(f"Album with beets_id:{album_id!r} not found in beets db.")

    items = album.items()
    data = to_album_resource(album, items)
    links = Links(self=str(request.url))
    if query_args.include == "items":
        return DocumentWithIncluded[AlbumResource, ItemResource](
            data=data,
            included=[to_item_resource(item) for item in items],
            links=links,
        )
    return DocumentWithIncluded[AlbumResource, ItemResource](data=data, links=links)


@albums_router.patch(
    "/{album_id}", response_model=DocumentWithIncluded[AlbumResource, ItemResource]
)
def patch_album(
    album_id: int,
    data: AlbumAttributes,
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[GetQueryParams, Query()],
) -> DocumentWithIncluded[AlbumResource, ItemResource]:
    """Patch album.

    Update the attributes of a single album. The change is written back to the beets
    library and to the metadata of the files (if applicable).

    Attributes that are not present in the body are left unchanged; an
    explicit ``null`` clears the field.
    """
    album: BeetsAlbum | None = lib.get_album(album_id)
    if not album:
        raise NotFoundError(f"Album with beets_id:{album_id!r} not found in beets db.")

    album.update(data.patch_data())
    album.try_sync(True, False)

    items = album.items()
    resource = to_album_resource(album, items)
    links = Links(self=str(request.url))
    if query_args.include == "items":
        return DocumentWithIncluded[AlbumResource, ItemResource](
            data=resource,
            included=[to_item_resource(item) for item in items],
            links=links,
        )
    return DocumentWithIncluded[AlbumResource, ItemResource](data=resource, links=links)


class DeleteQueryParams(BaseModel):
    delete_files: Annotated[
        bool,
        Field(
            description="Also delete the album's files from disk",
        ),
    ] = False


@albums_router.delete(
    "/{album_id}", response_model=DocumentWithIncluded[AlbumResource, ItemResource]
)
def delete_album(
    album_id: int,
    request: Request,
    lib: LibraryDep,
    query_args: Annotated[DeleteQueryParams, Query()],
) -> DocumentWithIncluded[AlbumResource, ItemResource]:
    """Delete album.

    Delete a single album from the beets library, together with all of its items.
    Use ``delete_files=true`` to also remove their files from disk.
    """
    album: BeetsAlbum | None = lib.get_album(album_id)
    if not album:
        raise NotFoundError(f"Album with beets_id:{album_id!r} not found in beets db.")

    resource = to_album_resource(album, album.items())
    album.remove(delete=query_args.delete_files)

    return DocumentWithIncluded[AlbumResource, ItemResource](
        data=resource, links=Links(self=str(request.url))
    )


# ----------------------------------- Bulk ----------------------------------- #
