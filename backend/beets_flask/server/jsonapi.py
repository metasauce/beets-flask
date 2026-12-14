"""Generic JSON:API-style type layer.

Only the generic spec types live here. Concrete attribute types and
resource/document aliases live next to their endpoints.
"""

from typing import Any

from pydantic import MISSING, BaseModel, ConfigDict


class Base(BaseModel):
    # field docstrings become JSON Schema descriptions
    model_config = ConfigDict(use_attribute_docstrings=True)


class Links(Base):
    """Pagination links of a response."""

    self: str
    """Canonical URL of the current document."""
    next: str | None = None
    """URL of the next page; null on the last page."""


class Meta(Base):
    """Additional information about a response."""

    total: int
    """Total number of items available (for pagination)."""


class ResourceIdentifier[T: str](Base):
    """Reference to a related resource by type and id."""

    type: T
    """Type of the referenced resource."""
    id: str
    """Id of the referenced resource."""


class Relationship[T: str](Base):
    """Linkage to one or many related resources."""

    data: ResourceIdentifier[T] | list[ResourceIdentifier[T]] | None = None
    """Null/empty list when nothing is related."""


class Resource[A: Base, T: str, Rel: Base | None = None](Base):
    """Primary resource object: the core unit of data in a response."""

    type: T
    """Resource type, e.g. ``item``."""
    id: str
    """Unique identifier of the resource."""
    attributes: A
    """The resource's own data."""
    relationships: Rel | MISSING = MISSING
    """Relationships by name; omitted when the resource has none."""


class Document[D: Resource[Any, Any, Any] | list[Resource[Any, Any, Any]]](Base):
    """Response document.

    Use ``Document[R]`` for one resource, ``Document[list[R]]`` for many.
    """

    data: D
    """Primary data."""
    links: Links
    """Links of the response."""
    meta: Meta | MISSING = MISSING
    """Additional information; omitted when not provided."""


class DocumentWithIncluded[
    D: Resource[Any, Any, Any] | list[Resource[Any, Any, Any]],
    I: Resource[Any, Any, Any],
](Document[D]):
    """Document with related resources embedded in full."""

    included: list[I] | MISSING = MISSING
    """Present only when ``include`` was passed."""
