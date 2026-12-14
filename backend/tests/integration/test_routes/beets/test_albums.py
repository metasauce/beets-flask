import os
from typing import ClassVar

import pytest
lazy from httpx import AsyncClient

from beets_flask.server.jsonapi import DocumentWithIncluded
from beets_flask.server.routes.beets._types import (
    AlbumRelationships,
    AlbumResource,
    ItemResource,
)
from tests.conftest import beets_id, beets_lib_album, beets_lib_item
from tests.mixins.database import IsolatedBeetsLibraryMixin
lazy from beets_flask.importer.types import BeetsAlbum


class TestGetAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``GET /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @staticmethod
    def _url(album_id: int, include: str | None = None) -> str:
        "Build the URL for a single album resource."
        return f"/api_v1/beets/albums/{album_id}" + (
            f"?include={include}" if include else ""
        )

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

        response = await client.get(self._url(beets_id(album), include))
        assert response.status_code == 200

        body = response.json()
        data = DocumentWithIncluded[AlbumResource, ItemResource].model_validate(body)
        assert data.links.self.endswith(self._url(beets_id(album), include))
        if include is None:
            assert "included" not in body
        else:
            assert isinstance(data.included, list)
            assert len(data.included) == n_included

    async def test_get_album_not_found(self, client: AsyncClient):
        """GET a non-existent album -> 404."""
        response = await client.get(self._url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]

    async def test_get_album_invalid_include(self, client: AsyncClient):
        """GET with an unsupported ``include`` value -> 422."""
        response = await client.get(self._url(beets_id(self._albums["a"]), "bogus"))
        assert response.status_code == 422

        data = response.json()
        assert data["type"] == "ValidationError"


class TestPatchAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``PATCH /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @staticmethod
    def _url(album_id: int) -> str:
        """Build the URL for a single album resource."""
        return f"/api_v1/beets/albums/{album_id}"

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

        response = await client.patch(self._url(album_id), json=updates)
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

        response = await client.patch(self._url(album_id), json={"album": "Album B2"})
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
            self._url(album_id), json={"album": None, "year": None}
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
        response = await client.patch(self._url(beets_id(self._albums["a"])), json={})
        assert response.status_code == 400

        data = response.json()
        assert data["type"] == "InvalidUsageError"

    async def test_patch_album_not_found(self, client: AsyncClient):
        """PATCH a non-existent album -> 404."""
        response = await client.patch(self._url(999999), json={"album": "Album X"})
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]


class TestDeleteAlbum(IsolatedBeetsLibraryMixin):
    """Tests for ``DELETE /api_v1/beets/albums/<album_id>``."""

    _albums: ClassVar[dict[str, BeetsAlbum]] = {}

    @staticmethod
    def _url(album_id: int, delete_files: bool | None = None) -> str:
        """Build the URL for a single album resource."""
        return f"/api_v1/beets/albums/{album_id}" + (
            "?delete_files=true" if delete_files else ""
        )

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

        response = await client.delete(self._url(beets_id(album)))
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

        response = await client.delete(self._url(beets_id(album), delete_files=True))
        assert response.status_code == 200

        assert self.beets_lib.get_album(beets_id(album)) is None
        assert not os.path.exists(item_path), "Item file still exists on disk"

    async def test_delete_album_not_found(self, client: AsyncClient):
        """DELETE a non-existent album -> 404."""
        response = await client.delete(self._url(999999))
        assert response.status_code == 404

        data = response.json()
        assert data["type"] == "NotFoundError"
        assert "999999" in data["message"]
