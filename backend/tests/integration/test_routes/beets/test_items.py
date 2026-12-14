import json
import os
from typing import ClassVar

import pytest
lazy from httpx import AsyncClient

from beets_flask.config import get_config
from beets_flask.server.jsonapi import Document, Meta
from beets_flask.server.routes.beets._types import (
    BulkResult,
    Cursor,
    Direction,
    ItemResource,
    ItemSortField,
    Sort,
)
from tests.conftest import beets_id, beets_lib_album, beets_lib_item
from tests.integration.test_routes.beets.helpers import (
    bulk_url,
    cursor_of,
    walk_pages,
)
from tests.mixins.database import IsolatedBeetsLibraryMixin
lazy from beets_flask.importer.types import BeetsAlbum, BeetsItem


def _item_url(item_id: int, delete_files: bool = False) -> str:
    """Build the URL for a single item resource."""
    return f"/api_v1/beets/items/{item_id}" + (
        "?delete_files=true" if delete_files else ""
    )


class TestGetItem(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/items/<item_id>``."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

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

        response = await client.get(_item_url(beets_id(item)))
        assert response.status_code == 200

        document = Document[ItemResource].model_validate(response.json())
        assert document.links.self.endswith(_item_url(beets_id(item)))

    async def test_get_item_not_found(self, client: AsyncClient):
        """GET a non-existent item -> 404."""
        response = await client.get(_item_url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"], "Error message does not name the item id"


class TestPatchItem(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/items/<item_id>``."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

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

        response = await client.patch(_item_url(item_id), json=updates)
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

        response = await client.patch(_item_url(item_id), json={"title": "Item B2"})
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

        response = await client.patch(_item_url(item_id), json={"title": None})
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
        response = await client.patch(_item_url(beets_id(self._items["a"])), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_item_not_found(self, client: AsyncClient):
        """PATCH a non-existent item -> 404."""
        response = await client.patch(_item_url(999999), json={"title": "Item X"})
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"], "Error message does not name the item id"


class TestDeleteItem(IsolatedBeetsLibraryMixin):
    """Tests for ``DELETE /api_v1/beets/items/<item_id>``."""

    _items: ClassVar[dict[str, BeetsItem]] = {}
    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib):  # type: ignore
        """Create the items used by all tests in this class.

        - ``"a"``: standalone item, deleted from the library only
        - ``"b"``: standalone item, deleted together with its file
        - ``"c"``: the only item of its album, deleted with ``with_album``
        """
        a = beets_lib_item(title="Item A", artist="Artist One")
        self.beets_lib.add(a)

        b = beets_lib_item(title="Item B", artist="Artist Two")
        self.beets_lib.add(b)

        album = beets_lib_album(album="Album Solo", albumartist="Solo Artist")
        self.beets_lib.add(album)
        c = beets_lib_item(album_id=album.id, title="Solo Track")
        self.beets_lib.add(c)

        self._items.update(a=a, b=b, c=c)
        self._albums["solo"] = album

    async def test_delete_item(self, client: AsyncClient):
        """DELETE removes the item from the library."""
        item_id = beets_id(self._items["a"])

        response = await client.delete(_item_url(item_id))
        assert response.status_code == 200

        # The response carries the item as it was before the deletion.
        document = Document[ItemResource].model_validate(response.json())
        assert document.data.id == str(item_id)
        assert document.data.attributes.title == "Item A"

        assert self.beets_lib.get_item(item_id) is None

    async def test_delete_item_removes_album_of_last_item(self, client: AsyncClient):
        """DELETE the last item of an album removes the album as well."""
        album = self._albums["solo"]
        item_id = beets_id(self._items["c"])

        response = await client.delete(_item_url(item_id))
        assert response.status_code == 200

        assert self.beets_lib.get_item(item_id) is None
        assert self.beets_lib.get_album(beets_id(album)) is None, (
            "Album was not removed"
        )

    async def test_delete_item_delete_files(self, client: AsyncClient):
        """DELETE with ``delete_files=true`` also removes the file from disk."""
        item = self._items["b"]
        item_path = os.fsdecode(item.path)
        assert os.path.exists(item_path)

        response = await client.delete(_item_url(beets_id(item), delete_files=True))
        assert response.status_code == 200

        assert self.beets_lib.get_item(beets_id(item)) is None
        assert not os.path.exists(item_path), "Item file still exists on disk"

    async def test_delete_item_not_found(self, client: AsyncClient):
        """DELETE a non-existent item -> 404."""
        response = await client.delete(_item_url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]


class TestGetItems(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/items/`` (bulk)."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @staticmethod
    def _titles(document: Document[list[ItemResource]]) -> list[str]:
        return [
            title
            for resource in document.data
            if (title := resource.attributes.title) is not None
        ]

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib) -> dict[str, BeetsItem]:
        """Create the items used by all tests in this class.

        Five items with distinct years and two artists, so sorting and
        filtering are deterministic (``year`` is not exposed in the item
        attributes, but the titles encode the sort order):

        - Tool A (2001), Tool B (2003), Tool C (2002)
        - Pink 0 (2000), Pink 4 (2004)
        """
        tool_a = beets_lib_item(title="Tool A", year=2001, artist="Tool")
        pink_0 = beets_lib_item(title="Pink 0", year=2000, artist="Pink Floyd")
        tool_b = beets_lib_item(title="Tool B", year=2003, artist="Tool")
        pink_4 = beets_lib_item(title="Pink 4", year=2004, artist="Pink Floyd")
        tool_c = beets_lib_item(title="Tool C", year=2002, artist="Tool")
        for item in (tool_a, pink_0, tool_b, pink_4, tool_c):
            self.beets_lib.add(item)

        self._items.update(
            tool_a=tool_a,
            pink_2000=pink_0,
            tool_b=tool_b,
            pink_2004=pink_4,
            tool_c=tool_c,
        )
        return self._items

    @pytest.mark.parametrize(
        "sort, expected",
        [
            ("year", ["Pink 0", "Tool A", "Tool C", "Tool B", "Pink 4"]),
            ("-year", ["Pink 4", "Tool B", "Tool C", "Tool A", "Pink 0"]),
            # Absent sort falls back to ``-added`` (newest first = reverse ids).
            ("-added", ["Tool C", "Pink 4", "Tool B", "Pink 0", "Tool A"]),
        ],
        ids=["asc", "desc", "newest_first"],
    )
    async def test_get_items_walk(
        self, client: AsyncClient, sort: str, expected: list[str]
    ):
        """Walking ``links.next`` yields every item exactly once, in sort order."""
        titles = [
            title
            async for document in walk_pages(
                client,
                bulk_url("items", sort=sort, limit=2),
                expected_total=5,
                model=Document[list[ItemResource]],
            )
            for title in self._titles(document)
        ]
        assert titles == expected

    async def test_get_items_cursor_keeps_filters(self, client: AsyncClient):
        """Pages after the first keep the filters of the original request."""
        titles = [
            title
            async for document in walk_pages(
                client,
                bulk_url("items", sort="year", limit=2, filter_query="artist:Tool"),
                expected_total=3,
                model=Document[list[ItemResource]],
            )
            for title in self._titles(document)
        ]
        assert titles == ["Tool A", "Tool C", "Tool B"]

    async def test_get_items_bare_request(self, client: AsyncClient):
        """A bare request applies the defaults (``-added``, limit 100)."""
        response = await client.get(bulk_url("items"))
        assert response.status_code == 200

        document = Document[list[ItemResource]].model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == 5
        assert len(document.data) == 5  # limit 100: single page
        assert self._titles(document) == [
            "Tool C",
            "Pink 4",
            "Tool B",
            "Pink 0",
            "Tool A",
        ]
        assert document.links is not None and document.links.next is None

    async def test_get_items_filter_ids(self, client: AsyncClient):
        """``filter_ids`` selects explicit items, even if some ids are unknown."""
        known = beets_id(self._items["tool_a"])
        response = await client.get(
            bulk_url("items", filter_ids=[known, 999999], sort="year")
        )
        assert response.status_code == 200

        document = Document[list[ItemResource]].model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == 1
        assert self._titles(document) == ["Tool A"]

    async def test_get_items_no_match(self, client: AsyncClient):
        """Filters matching nothing return an empty first and last page."""
        response = await client.get(
            bulk_url("items", filter_query="artist:NoSuchArtist")
        )
        assert response.status_code == 200

        document = Document[list[ItemResource]].model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == 0
        assert document.data == []
        assert document.links is not None and document.links.next is None

    @pytest.mark.parametrize(
        "params, expected_status",
        [
            ({"sort": "bogus"}, 422),
            ({"limit": 0}, 422),
            ({"limit": 1001}, 422),
            ({"cursor": "zznotbase64"}, 422),
            ({"filter_query": "year:notanumber"}, 400),
            ({"filter_ids": ["abc", "def"]}, 422),
        ],
        ids=[
            "bad_sort",
            "limit_zero",
            "limit_too_big",
            "bad_cursor",
            "bad_filter",
            "non_int_filter_ids",
        ],
    )
    async def test_get_items_invalid_params(
        self,
        client: AsyncClient,
        params: dict[str, object],
        expected_status: int,
    ):
        """Malformed query parameters are rejected by FastAPI or the query parser."""
        response = await client.get(bulk_url("items", **params))
        assert response.status_code == expected_status

    @pytest.mark.parametrize(
        "extra",
        [
            pytest.param({"sort": "year"}, id="sort"),
            pytest.param({"filter_query": "artist:Tool"}, id="filter_query"),
            pytest.param({"filter_ids": [1, 2]}, id="filter_ids"),
        ],
    )
    async def test_get_items_cursor_exclusive(
        self, client: AsyncClient, extra: dict[str, object]
    ):
        """A cursor cannot be combined with ``sort`` or the filters."""
        response = await client.get(bulk_url("items", limit=1))
        assert response.status_code == 200
        document = Document[list[ItemResource]].model_validate(response.json())
        cursor = cursor_of(document)

        response = await client.get(bulk_url("items", cursor=cursor, **extra))
        assert response.status_code == 422

    async def test_get_items_unknown_cursor_field(self, client: AsyncClient):
        """A cursor token with a forged sort field -> 422."""
        # Re-encode a valid cursor with a sort field outside ItemSortField.
        token = Cursor[Sort[ItemSortField]](
            sort=Sort[ItemSortField](field=ItemSortField.ADDED, direction=Direction.ASC)
        ).to_string()
        data = json.loads(Cursor._b64decode(token))
        data["sort"]["field"] = "path"
        forged = Cursor._b64encode(json.dumps(data, separators=(",", ":")).encode())

        response = await client.get(bulk_url("items", cursor=forged))
        assert response.status_code == 422


class TestPatchItems(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/items/`` (bulk)."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib) -> dict[str, BeetsItem]:
        """Three Tool items and two Radiohead items with distinct titles."""
        items = {
            "tool_a": beets_lib_item(title="Tool A", artist="Tool"),
            "tool_b": beets_lib_item(title="Tool B", artist="Tool"),
            "tool_c": beets_lib_item(title="Tool C", artist="Tool"),
            "radio_d": beets_lib_item(title="Radio D", artist="Radiohead"),
            "radio_e": beets_lib_item(title="Radio E", artist="Radiohead"),
        }
        for item in items.values():
            self.beets_lib.add(item)
        self._items.update(items)
        return items

    async def test_patch_items_by_query(self, client: AsyncClient):
        """PATCH updates all items matching ``filter_query``."""
        response = await client.patch(
            bulk_url("items", filter_query="artist:Tool"), json={"artist": "Tool 2"}
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 3

        # Persisted; the non-matching items are untouched.
        for key in ("tool_a", "tool_b", "tool_c"):
            item = self.beets_lib.get_item(beets_id(self._items[key]))
            assert item is not None and item.artist == "Tool 2"
            assert item.title == self._items[key].title  # unpatched attr unchanged
        for key in ("radio_d", "radio_e"):
            item = self.beets_lib.get_item(beets_id(self._items[key]))
            assert item is not None and item.artist == "Radiohead"

    async def test_patch_items_by_ids(self, client: AsyncClient):
        """PATCH updates only the items named by ``filter_ids``."""
        ids = [self._items["tool_a"].id, self._items["radio_d"].id]
        response = await client.patch(
            bulk_url("items", filter_ids=ids), json={"title": "Renamed"}
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2

        for key in ("tool_a", "radio_d"):
            item = self.beets_lib.get_item(beets_id(self._items[key]))
            assert item is not None and item.title == "Renamed"
        # Untouched items keep their titles.
        for key in ("tool_b", "radio_e"):
            item = self.beets_lib.get_item(beets_id(self._items[key]))
            assert item is not None and item.title == self._items[key].title

    async def test_patch_items_no_match(self, client: AsyncClient):
        """A filter matching nothing updates nothing but still succeeds."""
        response = await client.patch(
            bulk_url("items", filter_query="artist:NoSuchArtist"),
            json={"title": "X"},
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 0

        item = self.beets_lib.get_item(beets_id(self._items["radio_e"]))
        assert item is not None and item.title == "Radio E"

    async def test_patch_items_empty_body(self, client: AsyncClient):
        """PATCH without any attributes -> 400."""
        ids = [self._items["tool_b"].id, self._items["radio_e"].id]
        response = await client.patch(bulk_url("items", filter_ids=ids), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_items_without_filter(self, client: AsyncClient):
        """PATCH without a filter is rejected; nothing is updated."""
        before = self.beets_lib.get_item(beets_id(self._items["tool_a"]))
        assert before is not None

        response = await client.patch(bulk_url("items"), json={"title": "X"})
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        after = self.beets_lib.get_item(beets_id(self._items["tool_a"]))
        assert after is not None and after.title == before.title


class TestDeleteItems(IsolatedBeetsLibraryMixin):
    """Tests for ``DELETE /api_v1/beets/items/`` (bulk)."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib) -> dict[str, BeetsItem]:
        """Each test deletes its own group; the survivor never matches."""
        items = {
            "tool_a": beets_lib_item(title="Tool A", artist="Tool"),
            "tool_b": beets_lib_item(title="Tool B", artist="Tool"),
            "tool_c": beets_lib_item(title="Tool C", artist="Tool"),
            "radio_d": beets_lib_item(title="Radio D", artist="Radiohead"),
            "radio_e": beets_lib_item(title="Radio E", artist="Radiohead"),
            "survivor": beets_lib_item(title="Solo S", artist="Solo Artist"),
        }
        for item in items.values():
            self.beets_lib.add(item)
        self._items.update(items)
        return items

    async def _assert_deleted(self, keys: list[str]):
        for key in keys:
            assert self.beets_lib.get_item(beets_id(self._items[key])) is None
        assert self.beets_lib.get_item(beets_id(self._items["survivor"])) is not None

    async def test_delete_items_by_query(self, client: AsyncClient):
        """DELETE removes all items matching ``filter_query``."""
        response = await client.delete(bulk_url("items", filter_query="artist:Tool"))
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 3
        await self._assert_deleted(["tool_a", "tool_b", "tool_c"])

    async def test_delete_items_by_ids(self, client: AsyncClient):
        """DELETE removes only the items named by ``filter_ids``."""
        ids = [self._items["radio_d"].id, self._items["radio_e"].id, 999999]
        response = await client.delete(bulk_url("items", filter_ids=ids))
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2
        await self._assert_deleted(["radio_d", "radio_e"])

    async def test_delete_items_without_filter(self, client: AsyncClient):
        """DELETE without a filter is rejected; nothing is deleted."""
        before = len(list(self.beets_lib.items()))

        response = await client.delete(bulk_url("items"))
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        assert len(list(self.beets_lib.items())) == before


class TestReadonlyLibrary(IsolatedBeetsLibraryMixin):
    """Item writes are rejected while the library is configured read-only."""

    _items: ClassVar[dict[str, BeetsItem]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def items(self, setup_beetslib):  # type: ignore
        item = beets_lib_item(title="Item A", artist="Artist One")
        self.beets_lib.add(item)
        self._items["a"] = item

    @pytest.fixture(autouse=True)
    def readonly(self, setup_beetslib):  # type: ignore
        """Configure the library read-only for the duration of the test."""
        library = get_config().data.gui.library
        library.readonly = True
        yield
        library.readonly = False

    @pytest.mark.parametrize(
        "method, path, body",
        [
            ("PATCH", "/api_v1/beets/items/{item_id}", {"title": "X"}),
            ("DELETE", "/api_v1/beets/items/{item_id}", None),
            (
                "PATCH",
                "/api_v1/beets/items/?filter_ids={item_id}",
                {"title": "X"},
            ),
            ("DELETE", "/api_v1/beets/items/?filter_ids={item_id}", None),
        ],
        ids=["patch_item", "delete_item", "patch_items", "delete_items"],
    )
    async def test_readonly_rejects_writes(
        self,
        client: AsyncClient,
        method: str,
        path: str,
        body: dict[str, object] | None,
    ):
        item_id = beets_id(self._items["a"])

        response = await client.request(method, path.format(item_id=item_id), json=body)
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        item = self.beets_lib.get_item(item_id)
        assert item is not None and item.title == "Item A"
