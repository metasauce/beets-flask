from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import Annotated, Literal

from pydantic import Field

from beets_flask import log
from beets_flask.server.exceptions import InvalidUsageError

from ...jsonapi import Base, Relationship, Resource


@dataclass(frozen=True)
class ReadOnly:
    """Marker for a field that is read-only and cannot be modified."""

    value: bool = True


class BaseAttributes(Base):
    """Base class for resource attributes.

    Attributes that are not present in a PATCH body are left unchanged; an explicit
    ``null`` clears the field.
    """

    @classmethod
    @cache
    def readonly_fields(cls) -> set[str]:
        return {
            name
            for name, field in cls.model_fields.items()
            if any(isinstance(metadata, ReadOnly) for metadata in field.metadata)
        }

    def patch_data(self) -> dict[str, object]:
        """Construct a dict of attributes to update from the request body.

        Only includes attributes that are present in the request body and not read-only.
        Absent attributes are left unchanged; an explicit ``null`` clears the field.

        Basically the converter to beets' ``item.update()`` or ``album.update()``.
        """

        readonly_fields = type(self).readonly_fields()

        # ``model_fields_set`` are the attributes present in the request body:
        # absent fields are left unchanged, an explicit ``null`` clears.
        update_data: dict[str, object] = {}
        for key in self.model_fields_set:
            if key in readonly_fields:
                log.warning(
                    f"Attempt to update read-only attribute {key!r} in PATCH body. "
                    "This attribute will be ignored."
                )
                continue

            update_data[key] = getattr(self, key)

        if not update_data:
            raise InvalidUsageError("No attributes to update")

        return update_data


# ----------------------------------- Item ----------------------------------- #


class ItemAttributes(BaseAttributes):
    """The attributes of an item (track).

    Used both for the ``attributes`` of an item resource in responses and as the
    accepted request body of the PATCH endpoints.

    Attributes that are not present in a PATCH body are left unchanged; an explicit
    ``null`` clears the field.
    """

    title: Annotated[str | None, Field(description="The title of the item")] = None
    artist: Annotated[str | None, Field(description="The artist of the item")] = None


class ItemSortField(StrEnum):
    """The fields that items can be sorted by in the bulk endpoints.

    Single source of truth for the sortable fields: the ``sort`` query
    parameter of the items bulk endpoints accepts these fields,
    optionally prefixed with ``+`` (ascending) or ``-`` (descending);
    :class:`ItemSortField` parametrizes :class:`Sort` for the items
    endpoint, :meth:`values` provides the
    bare names, and the frontend type is generated from it via py2ts.
    """

    ADDED = "added"
    YEAR = "year"
    TITLE = "title"
    ARTIST = "artist"
    ALBUMARTIST = "albumartist"
    ALBUM = "album"
    TRACK = "track"
    DISC = "disc"
    LENGTH = "length"
    BITRATE = "bitrate"

    @classmethod
    def values(cls) -> list[str]:
        """The bare sortable field names, e.g. ``["added", "year", …]``."""
        return [field.value for field in cls]


ItemResource = Resource[ItemAttributes, Literal["item"]]


# ----------------------------------- Album ---------------------------------- #


class AlbumAttributes(BaseAttributes):
    """The attributes of an album."""

    album: Annotated[str | None, Field(description="The title of the album")] = None
    albumartist: Annotated[
        str | None, Field(description="The album artist of the album")
    ] = None
    year: Annotated[int | None, Field(description="The release year of the album")] = (
        None
    )


class AlbumSortField(StrEnum):
    """The fields that albums can be sorted by in the bulk endpoint.

    Parametrizes :class:`Sort` for the albums endpoint; ``added`` is the
    default sort (newest first).
    """

    ADDED = "added"
    ALBUM = "album"
    ALBUMARTIST = "albumartist"
    YEAR = "year"

    @classmethod
    def values(cls) -> list[str]:
        """The bare sortable field names."""
        return [field.value for field in cls]


class AlbumRelationships(Base):
    """Relationships of an album resource."""

    items: Relationship[Literal["item"]]
    """References to the album's items."""


AlbumResource = Resource[AlbumAttributes, Literal["album"], AlbumRelationships]


# ---------------------------------- Artist --------------------------------- #


# ---------------------------------- Common ---------------------------------- #


# ---------------------------------- Cursor ---------------------------------- #
