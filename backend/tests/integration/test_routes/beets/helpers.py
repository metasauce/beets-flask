"""Shared helpers of the beets API route tests."""

from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
lazy from collections.abc import AsyncGenerator

from pydantic import BaseModel
lazy from httpx import AsyncClient

from beets_flask.server.jsonapi import Meta


def bulk_url(resource: str, **params: object) -> str:
    """URL of a bulk endpoint, e.g. ``bulk_url("albums", sort="-year")``."""
    query = urlencode(params, doseq=True)
    return f"/api_v1/beets/{resource}/" + (f"?{query}" if query else "")


def next_url(document: Any) -> str | None:
    """Path+query of the typed ``links.next``, or ``None`` on the last page."""
    if document.links is None or document.links.next is None:
        return None
    url = urlsplit(document.links.next)
    return url.path + "?" + url.query


def cursor_of(document: Any) -> str:
    """The ``cursor`` query param of the typed ``links.next``."""
    assert document.links is not None and document.links.next is not None
    return parse_qs(urlsplit(document.links.next).query)["cursor"][0]


async def walk_pages[D: BaseModel](
    client: AsyncClient, url: str, expected_total: int, model: type[D]
) -> AsyncGenerator[D]:
    """Walk ``links.next`` until exhausted, yielding each page's document.

    Asserts on every page: valid document, stable ``meta.total`` and a
    present ``links.self``. Termination proves that ``links.next`` is absent
    on the last page and that the next links echo the page size.
    """
    next_page: str | None = url
    while next_page is not None:
        response = await client.get(next_page)
        assert response.status_code == 200
        document: Any = model.model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == expected_total
        assert document.links is not None and document.links.self

        yield document
        next_page = next_url(document)
