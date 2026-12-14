import json
import os
from typing import ClassVar

import pytest
lazy from httpx import AsyncClient

from beets_flask.config import get_config
from beets_flask.server.jsonapi import DocumentWithIncluded, Meta
from beets_flask.server.routes.beets._types import (
    AlbumRelationships,
    AlbumResource,
    AlbumSortField,
    BulkResult,
    Cursor,
    Direction,
    ItemResource,
    Sort,
)
from tests.conftest import beets_id, beets_lib_album, beets_lib_item
from tests.integration.test_routes.beets.helpers import (
    bulk_url,
    cursor_of,
    next_url,
    walk_pages,
)
from tests.mixins.database import IsolatedBeetsLibraryMixin
lazy from beets_flask.importer.types import BeetsAlbum, BeetsItem


def _album_url(
    album_id: int, include: str | None = None, delete_files: bool = False
) -> str:
    """Build the URL for a single album resource."""
    query = ""
    if include:
        query = f"?include={include}"
    elif delete_files:
        query = "?delete_files=true"
    return f"/api_v1/beets/albums/{album_id}{query}"


class TestGetAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib):  # type: ignore
        """Create the albums used by all tests in this class.

        - ``"a"``: album with two items
        - ``"b"``: album with one item
        - ``"c"``: album without items
        """
        a = beets_lib_album(album="Album A", albumartist="Artist One")
        self.beets_lib.add(a)
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 1"))
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 2"))

        b = beets_lib_album(album="Album B", albumartist="Artist Two")
        self.beets_lib.add(b)
        self.beets_lib.add(beets_lib_item(album_id=b.id, title="Track 3"))

        c = beets_lib_album(album="Album C", albumartist="Artist Three")
        self.beets_lib.add(c)

        self._albums.update(a=a, b=b, c=c)

    @pytest.mark.parametrize(
        "album_key, include, n_included",
        [
            ("a", None, 0),
            ("a", "items", 2),
            ("b", "items", 1),
            ("c", "items", 0),
        ],
        ids=["plain", "a_with_items", "b_with_items", "c_without_items"],
    )
    async def test_get_album(
        self,
        client: AsyncClient,
        album_key: str,
        include: str | None,
        n_included: int,
    ):
        """GET a single album, with or without its items included."""
        album = self.beets_lib.get_album(beets_id(self._albums[album_key]))
        assert album is not None

        response = await client.get(_album_url(beets_id(album), include))
        assert response.status_code == 200

        data = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(
            response.json()
        )
        assert data.links.self.endswith(_album_url(beets_id(album), include))
        if include is None:
            assert data.included is None
        else:
            assert isinstance(data.included, list)
            assert len(data.included) == n_included

    async def test_get_album_not_found(self, client: AsyncClient):
        """GET a non-existent album -> 404."""
        response = await client.get(_album_url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]

    async def test_get_album_invalid_include(self, client: AsyncClient):
        """GET with an unsupported ``include`` value -> 422."""
        response = await client.get(_album_url(beets_id(self._albums["a"]), "bogus"))
        assert response.status_code == 422

        data = response.json()
        assert data["type"] == "ValidationError"


class TestPatchAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib):  # type: ignore
        """Create the albums used by all tests in this class.

        - ``"a"``: album with two items
        - ``"b"``: album with one item
        - ``"c"``: album without items, its attributes are cleared with nulls
        """
        a = beets_lib_album(album="Album A", albumartist="Artist One")
        self.beets_lib.add(a)
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 1"))
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 2"))

        b = beets_lib_album(album="Album B", albumartist="Artist Two")
        self.beets_lib.add(b)
        self.beets_lib.add(beets_lib_item(album_id=b.id, title="Track 3"))

        c = beets_lib_album(album="Album C", albumartist="Artist Three")
        self.beets_lib.add(c)

        self._albums.update(a=a, b=b, c=c)

    async def test_patch_album(self, client: AsyncClient):
        """PATCH updates the given attributes and persists them in the library."""
        album_id = beets_id(self._albums["a"])
        updates = {
            "album": "Album A Updated",
            "albumartist": "Artist One Updated",
            "year": 2020,
        }

        response = await client.patch(_album_url(album_id), json=updates)
        assert response.status_code == 200

        document = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(
            response.json()
        )
        assert document.data.id == str(album_id)
        assert document.data.attributes.model_dump() == updates

        album = self.beets_lib.get_album(album_id)
        assert album is not None
        assert album.album == updates["album"]
        assert album.albumartist == updates["albumartist"]
        assert album.year == updates["year"]

    async def test_patch_album_partial(self, client: AsyncClient):
        """PATCH only the given attributes; absent ones are left unchanged."""
        album_id = beets_id(self._albums["b"])

        response = await client.patch(_album_url(album_id), json={"album": "Album B2"})
        assert response.status_code == 200

        document = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(
            response.json()
        )
        attributes = document.data.attributes.model_dump()
        assert attributes["album"] == "Album B2"
        assert attributes["albumartist"] == "Artist Two", (
            "Unpatched attribute was changed"
        )
        assert attributes["year"] == 1, "Unpatched attribute was changed"

        album = self.beets_lib.get_album(album_id)
        assert album is not None
        assert album.album == "Album B2"
        assert album.albumartist == "Artist Two"
        assert album.year == 1

    async def test_patch_album_null_clears_attribute(self, client: AsyncClient):
        """PATCH with an explicit ``null`` clears the attribute.

        Beets fixed fields cannot hold NULL: ``None`` is normalized to the
        field's empty value on store (``''`` for strings, ``0`` for numbers).
        """
        album_id = beets_id(self._albums["c"])

        response = await client.patch(
            _album_url(album_id), json={"album": None, "year": None}
        )
        assert response.status_code == 200

        document = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(
            response.json()
        )
        attributes = document.data.attributes.model_dump()

        # The null value normilization is a bit weird!
        # We might need to change this in beets!
        assert attributes["album"] == ""
        assert attributes["year"] == 0
        assert attributes["albumartist"] == "Artist Three", (
            "Unpatched attribute was changed"
        )

        album = self.beets_lib.get_album(album_id)
        assert album is not None
        assert album.album == ""
        assert album.year == 0

    async def test_patch_album_no_attributes(self, client: AsyncClient):
        """PATCH without any attributes -> 400."""
        response = await client.patch(_album_url(beets_id(self._albums["a"])), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_album_not_found(self, client: AsyncClient):
        """PATCH a non-existent album -> 404."""
        response = await client.patch(_album_url(999999), json={"album": "Album X"})
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]


class TestDeleteAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``DELETE /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib):  # type: ignore
        """Create the albums used by all tests in this class.

        - ``"a"``: album with two items, deleted from the library only
        - ``"b"``: album with one item, deleted together with its file
        """
        a = beets_lib_album(album="Album A", albumartist="Artist One")
        self.beets_lib.add(a)
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 1"))
        self.beets_lib.add(beets_lib_item(album_id=a.id, title="Track 2"))

        b = beets_lib_album(album="Album B", albumartist="Artist Two")
        self.beets_lib.add(b)
        self.beets_lib.add(beets_lib_item(album_id=b.id, title="Track 3"))

        self._albums.update(a=a, b=b)

    async def test_delete_album(self, client: AsyncClient):
        """DELETE removes the album and its items from the library."""
        album = self._albums["a"]
        item_ids = [beets_id(item) for item in album.items()]
        assert len(item_ids) == 2

        response = await client.delete(_album_url(beets_id(album)))
        assert response.status_code == 200

        # The response carries the album as it was before the deletion.
        document = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(
            response.json()
        )
        assert document.data.id == str(album.id)
        relationships = document.data.relationships
        assert isinstance(relationships, AlbumRelationships)
        data = relationships.items.data
        assert isinstance(data, list)
        assert [r.id for r in data] == [str(id) for id in item_ids]

        assert self.beets_lib.get_album(beets_id(album)) is None
        for item_id in item_ids:
            assert self.beets_lib.get_item(item_id) is None

    async def test_delete_album_delete_files(self, client: AsyncClient):
        """DELETE with ``delete_files=true`` also removes the files from disk."""
        album = self._albums["b"]
        item_path = os.fsdecode(album.items()[0].path)
        assert os.path.exists(item_path)

        response = await client.delete(_album_url(beets_id(album), delete_files=True))
        assert response.status_code == 200

        assert self.beets_lib.get_album(beets_id(album)) is None
        assert not os.path.exists(item_path), "Item file still exists on disk"

    async def test_delete_album_not_found(self, client: AsyncClient):
        """DELETE a non-existent album -> 404."""
        response = await client.delete(_album_url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]


class TestGetAlbums(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/albums/`` (bulk)."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @staticmethod
    def _names(
        document: DocumentWithIncluded[list[AlbumResource], ItemResource],
    ) -> list[str]:
        return [
            name
            for resource in document.data
            if (name := resource.attributes.album) is not None
        ]

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib) -> dict[str, BeetsAlbum]:
        """Create the albums used by all tests in this class.

        Five albums with distinct years, two album artists and varying
        item counts, so sorting, filtering and ``include=items`` are
        deterministic:

        - Album A (2001, Tool, 2 items), Album B (2003, Tool)
        - Album C (2000, Pink Floyd, 1 item), Album D (2004, Pink Floyd, 1)
        - Album E (2002, Tool)
        """
        albums = {
            "a": beets_lib_album(album="Album A", albumartist="Tool", year=2001),
            "b": beets_lib_album(album="Album B", albumartist="Tool", year=2003),
            "c": beets_lib_album(album="Album C", albumartist="Pink Floyd", year=2000),
            "d": beets_lib_album(album="Album D", albumartist="Pink Floyd", year=2004),
            "e": beets_lib_album(album="Album E", albumartist="Tool", year=2002),
        }
        for album in albums.values():
            self.beets_lib.add(album)
        for album_id, n_items in {
            albums["a"].id: 2,
            albums["c"].id: 1,
            albums["d"].id: 1,
        }.items():
            for i in range(n_items):
                self.beets_lib.add(
                    beets_lib_item(album_id=album_id, title=f"Track {i}")
                )

        self._albums.update(albums)
        return albums

    @pytest.mark.parametrize(
        "sort, expected",
        [
            ("year", ["Album C", "Album A", "Album E", "Album B", "Album D"]),
            ("-year", ["Album D", "Album B", "Album E", "Album A", "Album C"]),
            # Newest first = reverse insertion order (ids 1..5).
            ("-added", ["Album E", "Album D", "Album C", "Album B", "Album A"]),
        ],
        ids=["asc", "desc", "newest_first"],
    )
    async def test_get_albums_walk(
        self, client: AsyncClient, sort: str, expected: list[str]
    ):
        """Walking ``links.next`` yields every album exactly once, in sort order."""
        names = [
            name
            async for document in walk_pages(
                client,
                bulk_url("albums", sort=sort, limit=2),
                expected_total=5,
                model=DocumentWithIncluded[list[AlbumResource], ItemResource],
            )
            for name in self._names(document)
        ]
        assert names == expected

    async def test_get_albums_bare_request(self, client: AsyncClient):
        """A bare request applies the defaults (``-added``, limit 100)."""
        response = await client.get(bulk_url("albums"))
        assert response.status_code == 200

        document = DocumentWithIncluded[
            list[AlbumResource], ItemResource
        ].model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == 5
        assert len(document.data) == 5  # limit 100: single page
        assert self._names(document) == [
            "Album E",
            "Album D",
            "Album C",
            "Album B",
            "Album A",
        ]
        assert document.links is not None and document.links.next is None

    async def test_get_albums_cursor_keeps_filters(self, client: AsyncClient):
        """Pages after the first keep the filters of the original request."""
        names = [
            name
            async for document in walk_pages(
                client,
                bulk_url(
                    "albums", sort="year", limit=2, filter_query="albumartist:Tool"
                ),
                expected_total=3,
                model=DocumentWithIncluded[list[AlbumResource], ItemResource],
            )
            for name in self._names(document)
        ]
        assert names == ["Album A", "Album E", "Album B"]

    async def test_get_albums_include_items(self, client: AsyncClient):
        """``include=items`` embeds the items and is carried over by ``links.next``."""
        included: list[str] = []
        names: list[str] = []
        url = bulk_url("albums", sort="year", limit=2, include="items")
        while url is not None:
            response = await client.get(url)
            assert response.status_code == 200
            document = DocumentWithIncluded[
                list[AlbumResource], ItemResource
            ].model_validate(response.json())
            names.extend(self._names(document))
            assert isinstance(document.included, list)
            included.extend(
                title
                for resource in document.included
                if (title := resource.attributes.title) is not None
            )
            if document.links is not None and document.links.next is not None:
                assert "include=items" in document.links.next
            url = next_url(document)

        assert names == ["Album C", "Album A", "Album E", "Album B", "Album D"]
        assert sorted(included) == ["Track 0", "Track 0", "Track 0", "Track 1"]

    async def test_get_albums_filter_ids(self, client: AsyncClient):
        """``filter_ids`` selects explicit albums, even if some ids are unknown."""
        ids = [self._albums["a"].id, self._albums["e"].id, 999999]
        response = await client.get(bulk_url("albums", filter_ids=ids, sort="year"))
        assert response.status_code == 200

        document = DocumentWithIncluded[
            list[AlbumResource], ItemResource
        ].model_validate(response.json())
        assert isinstance(document.meta, Meta) and document.meta.total == 2
        assert self._names(document) == ["Album A", "Album E"]

    async def test_get_albums_no_match(self, client: AsyncClient):
        """Filters matching nothing return an empty first and last page."""
        response = await client.get(
            bulk_url("albums", filter_query="albumartist:NoSuchArtist")
        )
        assert response.status_code == 200

        document = DocumentWithIncluded[
            list[AlbumResource], ItemResource
        ].model_validate(response.json())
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
            ({"include": "bogus"}, 422),
        ],
        ids=[
            "bad_sort",
            "limit_zero",
            "limit_too_big",
            "bad_cursor",
            "bad_filter",
            "non_int_filter_ids",
            "bad_include",
        ],
    )
    async def test_get_albums_invalid_params(
        self,
        client: AsyncClient,
        params: dict[str, object],
        expected_status: int,
    ):
        """Malformed query parameters are rejected by FastAPI or the query parser."""
        response = await client.get(bulk_url("albums", **params))
        assert response.status_code == expected_status

    @pytest.mark.parametrize(
        "extra",
        [
            pytest.param({"sort": "year"}, id="sort"),
            pytest.param({"filter_query": "albumartist:Tool"}, id="filter_query"),
            pytest.param({"filter_ids": [1, 2]}, id="filter_ids"),
        ],
    )
    async def test_get_albums_cursor_exclusive(
        self, client: AsyncClient, extra: dict[str, object]
    ):
        """A cursor cannot be combined with ``sort`` or the filters."""
        response = await client.get(bulk_url("albums", limit=1))
        assert response.status_code == 200
        document = DocumentWithIncluded[
            list[AlbumResource], ItemResource
        ].model_validate(response.json())
        cursor = cursor_of(document)

        response = await client.get(bulk_url("albums", cursor=cursor, **extra))
        assert response.status_code == 422

    async def test_get_albums_unknown_cursor_field(self, client: AsyncClient):
        """A cursor token with a forged sort field -> 422."""
        # Re-encode a valid cursor with a sort field outside AlbumSortField.
        token = Cursor[Sort[AlbumSortField]](
            sort=Sort[AlbumSortField](
                field=AlbumSortField.ADDED, direction=Direction.ASC
            )
        ).to_string()
        data = json.loads(Cursor._b64decode(token))
        data["sort"]["field"] = "path"
        forged = Cursor._b64encode(json.dumps(data, separators=(",", ":")).encode())

        response = await client.get(bulk_url("albums", cursor=forged))
        assert response.status_code == 422


class TestPatchAlbums(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/albums/`` (bulk)."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib) -> dict[str, BeetsAlbum]:
        """Two Tool albums and two Pink Floyd albums with distinct years."""
        albums = {
            "tool_2001": beets_lib_album(
                album="Album A", albumartist="Tool", year=2001
            ),
            "tool_2003": beets_lib_album(
                album="Album B", albumartist="Tool", year=2003
            ),
            "pink_2000": beets_lib_album(
                album="Album C", albumartist="Pink Floyd", year=2000
            ),
            "pink_2004": beets_lib_album(
                album="Album D", albumartist="Pink Floyd", year=2004
            ),
        }
        for album in albums.values():
            self.beets_lib.add(album)
        self._albums.update(albums)
        return albums

    async def test_patch_albums_by_query(self, client: AsyncClient):
        """PATCH updates all albums matching ``filter_query``."""
        response = await client.patch(
            bulk_url("albums", filter_query="albumartist:Tool"),
            json={"albumartist": "Tool 2", "year": 1999},
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2

        for key in ("tool_2001", "tool_2003"):
            album = self.beets_lib.get_album(beets_id(self._albums[key]))
            assert album is not None
            assert album.albumartist == "Tool 2"
            assert album.year == 1999
            assert album.album == self._albums[key].album  # unpatched attr unchanged
        for key in ("pink_2000", "pink_2004"):
            album = self.beets_lib.get_album(beets_id(self._albums[key]))
            assert album is not None and album.albumartist == "Pink Floyd"

    async def test_patch_albums_by_ids(self, client: AsyncClient):
        """PATCH updates only the albums named by ``filter_ids``."""
        ids = [self._albums["pink_2000"].id, self._albums["pink_2004"].id]
        response = await client.patch(
            bulk_url("albums", filter_ids=ids), json={"year": 2020}
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2

        for key in ("pink_2000", "pink_2004"):
            album = self.beets_lib.get_album(beets_id(self._albums[key]))
            assert album is not None and album.year == 2020
        # Untouched albums keep their titles.
        for key in ("tool_2001", "tool_2003"):
            album = self.beets_lib.get_album(beets_id(self._albums[key]))
            assert album is not None and album.album == self._albums[key].album

    async def test_patch_albums_no_match(self, client: AsyncClient):
        """A filter matching nothing updates nothing but still succeeds."""
        response = await client.patch(
            bulk_url("albums", filter_query="albumartist:NoSuchArtist"),
            json={"year": 0},
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 0

        album = self.beets_lib.get_album(beets_id(self._albums["tool_2001"]))
        assert album is not None and album.album == "Album A"

    async def test_patch_albums_empty_body(self, client: AsyncClient):
        """PATCH without any attributes -> 400."""
        ids = [self._albums["tool_2001"].id, self._albums["pink_2000"].id]
        response = await client.patch(bulk_url("albums", filter_ids=ids), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_albums_without_filter(self, client: AsyncClient):
        """PATCH without a filter is rejected; nothing is updated."""
        before = self.beets_lib.get_album(beets_id(self._albums["pink_2000"]))
        assert before is not None

        response = await client.patch(bulk_url("albums"), json={"year": 1})
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        after = self.beets_lib.get_album(beets_id(self._albums["pink_2000"]))
        assert after is not None and after.year == before.year


class TestDeleteAlbums(IsolatedBeetsLibraryMixin):
    """Tests for ``DELETE /api_v1/beets/albums/`` (bulk)."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}
    _album_items: ClassVar[dict[str, BeetsItem]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib) -> dict[str, BeetsAlbum]:
        """Each test deletes its own group; the survivor never matches."""
        albums = {
            "tool_a": beets_lib_album(album="Album A", albumartist="Tool", year=2001),
            "tool_b": beets_lib_album(album="Album B", albumartist="Tool", year=2003),
            "pink_c": beets_lib_album(
                album="Album C", albumartist="Pink Floyd", year=2000
            ),
            "pink_d": beets_lib_album(
                album="Album D", albumartist="Pink Floyd", year=2004
            ),
            "survivor": beets_lib_album(
                album="Album E", albumartist="Solo Artist", year=2002
            ),
        }
        for album in albums.values():
            self.beets_lib.add(album)
        track_of = {
            "tool_a": beets_lib_item(album_id=albums["tool_a"].id, title="A Track"),
            "pink_c": beets_lib_item(album_id=albums["pink_c"].id, title="C Track"),
        }
        for item in track_of.values():
            self.beets_lib.add(item)

        self._albums.update(albums)
        self._album_items.update(track_of)
        return albums

    async def _assert_deleted(self, keys: list[str]):
        for key in keys:
            assert self.beets_lib.get_album(beets_id(self._albums[key])) is None
            # Deleting an album removes its items as well.
            item = self._album_items.get(key)
            if item is not None:
                assert self.beets_lib.get_item(beets_id(item)) is None
        assert self.beets_lib.get_album(beets_id(self._albums["survivor"])) is not None

    async def test_delete_albums_by_query(self, client: AsyncClient):
        """DELETE removes all albums matching ``filter_query``."""
        response = await client.delete(
            bulk_url("albums", filter_query="albumartist:Tool")
        )
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2
        await self._assert_deleted(["tool_a", "tool_b"])

    async def test_delete_albums_by_ids(self, client: AsyncClient):
        """DELETE removes only the albums named by ``filter_ids``."""
        ids = [self._albums["pink_c"].id, self._albums["pink_d"].id, 999999]
        response = await client.delete(bulk_url("albums", filter_ids=ids))
        assert response.status_code == 200
        assert BulkResult.model_validate(response.json()).meta.total == 2
        await self._assert_deleted(["pink_c", "pink_d"])

    async def test_delete_albums_without_filter(self, client: AsyncClient):
        """DELETE without a filter is rejected; nothing is deleted."""
        before = len(list(self.beets_lib.albums()))

        response = await client.delete(bulk_url("albums"))
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        assert len(list(self.beets_lib.albums())) == before


class TestReadonlyLibrary(IsolatedBeetsLibraryMixin):
    """Album writes are rejected while the library is configured read-only."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @pytest.fixture(scope="class", autouse=True)
    def albums(self, setup_beetslib):  # type: ignore
        album = beets_lib_album(album="Album A", albumartist="Artist One")
        self.beets_lib.add(album)
        self._albums["a"] = album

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
            ("PATCH", "/api_v1/beets/albums/{album_id}", {"album": "X"}),
            ("DELETE", "/api_v1/beets/albums/{album_id}", None),
            (
                "PATCH",
                "/api_v1/beets/albums/?filter_ids={album_id}",
                {"album": "X"},
            ),
            ("DELETE", "/api_v1/beets/albums/?filter_ids={album_id}", None),
        ],
        ids=["patch_album", "delete_album", "patch_albums", "delete_albums"],
    )
    async def test_readonly_rejects_writes(
        self,
        client: AsyncClient,
        method: str,
        path: str,
        body: dict[str, object] | None,
    ):
        album_id = beets_id(self._albums["a"])

        response = await client.request(
            method, path.format(album_id=album_id), json=body
        )
        assert response.status_code == 400
        assert response.json()["type"] == "InvalidUsageError"

        album = self.beets_lib.get_album(album_id)
        assert album is not None and album.album == "Album A"
