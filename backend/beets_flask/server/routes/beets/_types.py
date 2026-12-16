import base64
import json
from enum import StrEnum
from typing import Annotated, ClassVar, Literal, Self
lazy from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from beets_flask.server.exceptions import InvalidUsageError

from ...jsonapi import Base, Meta, Relationship, Resource


class BaseAttributes(Base):
    """Base class for resource attributes.

    Attributes that are not present in a PATCH body are left unchanged; an explicit
    ``null`` clears the field.
    """

    def patch_data(self) -> dict[str, object]:
        """Construct a dict of attributes to update from the request body.

        Absent attributes are left unchanged; an explicit ``null`` clears the field.

        Basically the converter to beets' ``item.update()`` or ``album.update()``.
        """

        # ``model_fields_set`` are the attributes present in the request body:
        # absent fields are left unchanged, an explicit ``null`` clears.
        update_data: dict[str, object] = {
            key: getattr(self, key) for key in self.model_fields_set
        }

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


class ArtistAttributes(Base):
    """The aggregated attributes of an artist.

    Artists are not a beets entity: they are derived from the library by
    splitting the ``artist``/``albumartist`` fields on the configured
    artist separators and aggregating the matching items and albums.
    """

    artist: Annotated[str, Field(description="The name of the artist")]
    album_count: Annotated[int, Field(description="The number of albums of the artist")]
    item_count: Annotated[
        int, Field(description="The number of items (tracks) of the artist")
    ]
    first_item_added: Annotated[
        datetime | None,
        Field(description="When the artist's first item was added"),
    ] = None
    last_item_added: Annotated[
        datetime | None,
        Field(description="When the artist's most recent item was added"),
    ] = None
    first_album_added: Annotated[
        datetime | None,
        Field(description="When the artist's first album was added"),
    ] = None
    last_album_added: Annotated[
        datetime | None,
        Field(description="When the artist's most recent album was added"),
    ] = None


class ArtistSortField(StrEnum):
    """The fields that artists can be sorted by in the bulk endpoint.

    Parametrizes :class:`Sort` for the artists endpoint; ``artist`` is the
    default sort (ascending).
    """

    ARTIST = "artist"
    ALBUM_COUNT = "album_count"
    ITEM_COUNT = "item_count"

    @classmethod
    def values(cls) -> list[str]:
        """The bare sortable field names."""
        return [field.value for field in cls]


ArtistResource = Resource[ArtistAttributes, Literal["artist"]]


# ---------------------------------- Common ---------------------------------- #


class BulkFilterQueryParams(BaseModel):
    """The filter query parameters for the bulk endpoints."""

    filter_query: str | None = Field(
        None,
        description="A beets query string to filter the results, e.g. `year:2020`. For "
        "more infomration see the [beets query syntax]"
        "(https://beets.readthedocs.io/en/latest/reference/query.html).",
    )
    filter_ids: list[int] | None = Field(
        None,
        description="A list of beets ids to filter by, e.g. `1,2,3`.",
    )


class DeleteQueryParams(BaseModel):
    """The query parameters of the delete endpoints."""

    delete_files: bool = Field(
        False,
        description="Also delete the files from disk",
    )


class BulkDeleteQueryParams(DeleteQueryParams, BulkFilterQueryParams):
    """The filter and delete query parameters of the bulk delete endpoints."""


class BulkResult(Base):
    """The result of a bulk operation (e.g. update or delete).

    ``meta.total`` is the number of entities the operation was applied
    to.
    """

    meta: Meta
    """The number of entities the operation was applied to."""


# ---------------------------------- Cursor ---------------------------------- #


class Direction(StrEnum):
    """The direction of sorting."""

    ASC = "+"
    DESC = "-"


class Sort[F: StrEnum](BaseModel):
    """Base of the endpoint sort models, parametrized over the sort-field enum.

    E.g. ``Sort[ItemSortField]`` sorts the items of the items endpoint.
    :meth:`from_str` parses the ``+field`` / ``-field`` ``sort`` query
    parameter into a sort instance.
    """

    field: F
    direction: Direction = Direction.ASC

    @classmethod
    def from_str(cls, s: str) -> Sort:
        """Parse a sort string like ``+title`` or ``-artist``."""
        if not s:
            raise ValueError("Sort string cannot be empty")

        direction = Direction.ASC
        if s[0] in (Direction.ASC, Direction.DESC):
            direction = Direction(s[0])
            s = s[1:]

        # The sort-field enum of the parametrization, e.g. ItemSortField.
        field_enum = cls.model_fields["field"].annotation
        assert field_enum is not None
        try:
            field = field_enum(s)
        except ValueError:
            raise ValueError(f"Invalid sort field: {s!r}")

        return cls(field=field, direction=direction)


class Cursor[S: Sort](BaseModel):
    """Keyset cursor that encodes the full query state.

    Carries the page's ``sort`` (a sort model parametrized over the
    endpoint's field enum, e.g. ``Sort[ItemSortField]``), the filters,
    and the last seen row
    (``last_value``/``last_id``) anchoring the next page. An unanchored
    cursor (without ``last_value``/``last_id``) returns the first page.

    ``last_id`` is the row's ``id`` for the beets entities; for derived
    resources without an id (e.g. artists) it holds the unique tiebreaker
    of the sort (the artist's name).

    The token format is the model itself: :meth:`to_string` dumps the model
    (``exclude_none``) to an opaque base64 token; :meth:`from_string`
    validates it back into ``Cursor[...]``, so tampered tokens (e.g. an
    unknown sort field) are rejected by pydantic.
    """

    sort: S
    filter_query: str | None = None
    filter_ids: list[int] | None = None
    last_value: str | None = None
    last_id: int | str | None = None

    def next(self, last_value: str | None, last_id: int | str | None) -> Cursor:
        """The anchored cursor for the page after ``last_value``/``last_id``."""
        return self.model_copy(update={"last_value": last_value, "last_id": last_id})

    def to_string(self) -> str:
        """Serialize the cursor to an opaque, URL-safe base64 token."""
        return self._b64encode(self.model_dump_json(exclude_none=True).encode())

    @classmethod
    def from_string(cls, token: str) -> Cursor:
        """Deserialize a token produced by :meth:`to_string`.

        Raises
        ------
        ValueError
            If the token is not valid base64/JSON.

        """
        try:
            payload = json.loads(cls._b64decode(token))
        except Exception as exc:
            raise ValueError(f"Invalid cursor string: {token}") from exc
        return cls.model_validate(payload)

    @staticmethod
    def _b64encode(raw: bytes) -> str:
        """URL-safe base64 without padding."""
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    @staticmethod
    def _b64decode(token: str) -> bytes:
        """Decode URL-safe base64, tolerating missing padding."""
        return base64.urlsafe_b64decode(token.encode() + b"=" * (-len(token) % 4))


class CursorQueryParams(BaseModel):
    """The pagination query parameters of the bulk GET endpoints.

    ``cursor`` is self-contained, so it is mutually exclusive with ``sort``
    and the filters. The endpoint's subclass redeclares ``cursor`` and
    ``sort`` typed with its sort-field enum and sets ``default_sort``.
    """

    limit: Annotated[
        int,
        Field(description="Page size min 1, max 1000.", ge=1, le=1000),
    ] = 100

    # Redeclared by the endpoint subclass with its sort-field enum.
    cursor: Cursor | None = None
    sort: Sort | None = None

    default_sort: ClassVar[Sort]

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

    def to_cursor(self) -> Cursor:
        """Derive the page's cursor from the query params.

        Follow-up pages carry a decoded, self-contained ``cursor``; for the
        first page the cursor is built from ``sort`` (default
        ``default_sort``) and the filters.
        """
        if self.cursor is not None:
            return self.cursor

        return Cursor(
            sort=self.sort or type(self).default_sort,
            filter_query=getattr(self, "filter_query", None),
            filter_ids=getattr(self, "filter_ids", None),
        )
