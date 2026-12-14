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
