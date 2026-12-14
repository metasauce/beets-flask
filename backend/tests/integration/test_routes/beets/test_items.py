from typing import ClassVar

import pytest
lazy from httpx import AsyncClient

from beets_flask.server.jsonapi import Document
from beets_flask.server.routes.beets._types import (
    ItemResource,
)
from tests.conftest import beets_id, beets_lib_item
from tests.mixins.database import IsolatedBeetsLibraryMixin
lazy from beets_flask.importer.types import BeetsItem


class TestGetItem(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/items/<item_id>``."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @staticmethod
    def _url(item_id: int) -> str:
        """Build the URL for a single item resource."""
        return f"/api_v1/beets/items/{item_id}"

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib):  # type: ignore
        """Create the items used by all tests in this class."""
        item = beets_lib_item(title="Item A", artist="Artist One")
        self.beets_lib.add(item)
        self._items["a"] = item

    async def test_get_item(self, client: AsyncClient):
        """GET a single item."""
        item = self.beets_lib.get_item(beets_id(self._items["a"]))
        assert item is not None

        response = await client.get(self._url(beets_id(item)))
        assert response.status_code == 200

        document = Document[ItemResource].model_validate(response.json())
        assert document.links.self.endswith(self._url(beets_id(item)))

    async def test_get_item_not_found(self, client: AsyncClient):
        """GET a non-existent item -> 404."""
        response = await client.get(self._url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"], "Error message does not name the item id"


class TestPatchItem(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/items/<item_id>``."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @staticmethod
    def _url(item_id: int) -> str:
        """Build the URL for a single item resource."""
        return f"/api_v1/beets/items/{item_id}"

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib):  # type: ignore
        """Create the items used by all tests in this class.

        - ``"a"``: item whose attributes are fully updated
        - ``"b"``: item whose ``title`` is updated
        - ``"c"``: item whose ``title`` is cleared with an explicit ``null``
        """
        a = beets_lib_item(title="Item A", artist="Artist One")
        self.beets_lib.add(a)

        b = beets_lib_item(title="Item B", artist="Artist Two")
        self.beets_lib.add(b)

        c = beets_lib_item(title="Item C", artist="Artist Three")
        self.beets_lib.add(c)

        self._items.update(a=a, b=b, c=c)

    async def test_patch_item(self, client: AsyncClient):
        """PATCH updates the given attributes and persists them in the library."""
        item_id = beets_id(self._items["a"])
        updates = {"title": "Item A Updated", "artist": "Artist One Updated"}

        response = await client.patch(self._url(item_id), json=updates)
        assert response.status_code == 200

        document = Document[ItemResource].model_validate(response.json())
        assert document.data.id == str(item_id)
        assert document.data.attributes.model_dump() == updates

        item = self.beets_lib.get_item(item_id)
        assert item is not None
        assert item.title == updates["title"]
        assert item.artist == updates["artist"]

    async def test_patch_item_partial(self, client: AsyncClient):
        """PATCH only the given attributes; absent ones are left unchanged."""
        item_id = beets_id(self._items["b"])

        response = await client.patch(self._url(item_id), json={"title": "Item B2"})
        assert response.status_code == 200

        document = Document[ItemResource].model_validate(response.json())
        attributes = document.data.attributes.model_dump()
        assert attributes["title"] == "Item B2"
        assert attributes["artist"] == "Artist Two", "Unpatched attribute was changed"

        item = self.beets_lib.get_item(item_id)
        assert item is not None
        assert item.title == "Item B2"
        assert item.artist == "Artist Two"

    async def test_patch_item_null_clears_attribute(self, client: AsyncClient):
        """PATCH with an explicit ``null`` clears the attribute.

        Beets fixed fields cannot hold NULL: ``None`` is normalized to the
        field's empty value on store (``''`` for strings, ``0`` for numbers).
        """
        item_id = beets_id(self._items["c"])

        response = await client.patch(self._url(item_id), json={"title": None})
        assert response.status_code == 200

        document = Document[ItemResource].model_validate(response.json())
        attributes = document.data.attributes.model_dump()

        # The null value normilization is a bit weird!
        # We might need to change this in beets!
        assert attributes["title"] == ""
        assert attributes["artist"] == "Artist Three", "Unpatched attribute was changed"

        item = self.beets_lib.get_item(item_id)
        assert item is not None
        assert item.title == ""

    async def test_patch_item_no_attributes(self, client: AsyncClient):
        """PATCH without any attributes -> 400."""
        response = await client.patch(self._url(beets_id(self._items["a"])), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_item_not_found(self, client: AsyncClient):
        """PATCH a non-existent item -> 404."""
        response = await client.patch(self._url(999999), json={"title": "Item X"})
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"], "Error message does not name the item id"
