"""Unit tests for the art extension interface and its providers."""

import json
import shutil
from pathlib import Path
lazy from collections.abc import Awaitable, Callable

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from mediafile import Image, MediaFile

from beets_flask.extensions.art import ArtResult, ArtSource
from beets_flask.extensions.providers import ART_SOURCES
from beets_flask.extensions.providers import discogs as discogs_module
from beets_flask.extensions.providers.bandcamp import BandcampArtSource
from beets_flask.extensions.providers.discogs import DiscogsArtSource
from beets_flask.extensions.providers.file import FileArtSource
from beets_flask.extensions.providers.musicbrainz import MusicbrainzArtSource
from beets_flask.extensions.providers.spotify import SpotifyArtSource
from beets_flask.server.routes.art_preview import make_session


class TestArtResult:
    def test_from_url(self):
        result = ArtResult.from_url("https://example.com/x.jpg")
        assert result.urls == ["https://example.com/x.jpg"]
        assert result.data is None
        assert result.content_type is None

    def test_from_urls(self):
        urls = ["a", "b"]
        result = ArtResult.from_urls(urls)
        assert result.urls == urls
        assert result.data is None
        assert result.content_type is None

    def test_from_data(self):
        data = b"data"
        content_type = "image/png"
        result = ArtResult.from_data(data=data, content_type=content_type)
        assert result.urls == []
        assert result.data == data
        assert result.content_type == content_type


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        # Spotify
        (
            "https://open.spotify.com/album/4zY3KmQkPOCEln8TWT9exA",
            SpotifyArtSource,
        ),
        (
            "http://open.spotify.com/album/4zY3KmQkPOCEln8TWT9exA",
            SpotifyArtSource,
        ),
        (
            "https://open.spotify.com.evil.com/album/x",
            None,
        ),
        (
            "https://evil.com/?x=open.spotify.com/album/4zY3KmQkPOCEln8TWT9exA",
            None,
        ),
        (
            "ftp://open.spotify.com/album/4zY3KmQkPOCEln8TWT9exA",
            None,
        ),
        # Musicbrainz
        (
            "https://musicbrainz.org/release/1cf2ae06-bb5e-4256-af6c-e40d406abba5",
            MusicbrainzArtSource,
        ),
        (
            "https://notmusicbrainz.org/release/1cf2ae06-bb5e-4256-af6c-e40d406abba5",
            None,
        ),
        (
            "https://musicbrainz.org.evil.com/release/1cf2ae06-bb5e-4256-af6c-e40d406abba5",
            None,
        ),
        (
            "https://evil.com/?x=musicbrainz.org/release/1cf2ae06-bb5e-4256-af6c-e40d406abba5",
            None,
        ),
        # Bandcamp
        ("https://artist.bandcamp.com/album/x", BandcampArtSource),
        ("https://bandcamp.com/album/x", BandcampArtSource),
        ("https://notbandcamp.com/album/x", None),
        ("https://bandcamp.com.evil.com/album/x", None),
        ("https://evil.com/?x=bandcamp.com/album/x", None),
        # Discogs
        ("https://www.discogs.com/release/249504", DiscogsArtSource),
        ("https://discogs.com/release/249504-Various-Space-Jam", DiscogsArtSource),
        ("https://www.discogs.com/Artist-Name/release/249504", DiscogsArtSource),
        ("https://www.discogs.com.evil.com/release/249504", None),
        ("https://evil.com/?x=www.discogs.com/release/249504", None),
        ("ftp://www.discogs.com/release/249504", None),
        ("https://www.discogs.com/artist/249504", None),
        ("https://www.discogs.com/release/not-a-number", None),
        ("https://notdiscogs.com/release/249504", None),
        ("https://www.discogs.com/artist/1?x=/release/249504", None),
        ("https://www.discogs.com/artist/1#/release/249504", None),
        ("HTTPS://WWW.DISCOGS.COM/release/249504", DiscogsArtSource),
        ("https://www.discogs.com:443/release/249504", DiscogsArtSource),
        ("https://[abc]/release/249504", None),
        # Other
        (
            "https://example.com/album/x",
            None,
        ),
        ("https://example.com/release/x", None),
    ],
)
def test_art_source_matches(url: str, expected: type[ArtSource] | None):
    valid_sources = [s for s in ART_SOURCES if s.matches(url)]

    if expected is None:
        assert not valid_sources
    else:
        assert len(valid_sources) == 1
        assert isinstance(valid_sources[0], expected)


class TestSpotifyArtSourceGetArt:
    url = "https://open.spotify.com/album/4zY3KmQkPOCEln8TWT9exA"

    async def get_art(
        self,
        handler: Callable[[web.Request], Awaitable[web.Response]],
    ) -> ArtResult | None:
        """Call ``get_art`` against a loopback server serving ``handler`` at /oembed."""
        app = web.Application()
        app.router.add_get("/oembed", handler)
        async with TestClient(TestServer(app)) as client:
            source = SpotifyArtSource()
            source.oembed_base = f"http://127.0.0.1:{client.server.port}/oembed"  # type: ignore[misc]
            return await source.get_art(self.url, client.session)

    @pytest.mark.asyncio
    async def test_returns_art_from_thumbnail(self):
        thumbnail = (
            "https://image-cdn-ak.spotifycdn.com/image/"
            "ab67616d00001e0220453e7ab1c42d598d8ff24b"
        )

        async def oembed(request: web.Request) -> web.Response:
            return web.json_response({"thumbnail_url": thumbnail})

        result = await self.get_art(oembed)

        assert result == ArtResult.from_url(thumbnail)

    @pytest.mark.asyncio
    async def test_returns_none_without_thumbnail(self):
        async def oembed(request: web.Request) -> web.Response:
            return web.json_response({"foo": "bar"})

        result = await self.get_art(oembed)

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_http_error(self):
        async def oembed(request: web.Request) -> web.Response:
            return web.Response(status=404)

        result = await self.get_art(oembed)

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_client_error(self):
        # A non-JSON content type makes `response.json()` raise a ContentTypeError.
        async def oembed(request: web.Request) -> web.Response:
            return web.Response(text="oops")

        result = await self.get_art(oembed)

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_invalid_json(self):
        async def oembed(request: web.Request) -> web.Response:
            return web.Response(text="not-json", content_type="application/json")

        result = await self.get_art(oembed)

        assert result is None


class TestMusicbrainzArtSourceGetArt:
    release_id = "1cf2ae06-bb5e-4256-af6c-e40d406abba5"
    url = f"https://musicbrainz.org/release/{release_id}"

    @pytest.mark.asyncio
    async def test_returns_coverart_candidates(self):
        async with aiohttp.ClientSession() as session:
            result = await MusicbrainzArtSource().get_art(self.url, session)

        assert result == ArtResult.from_urls(
            [
                f"https://coverartarchive.org/release/{self.release_id}/front-250",
                f"https://coverartarchive.org/release/{self.release_id}/front",
            ]
        )

    @pytest.mark.asyncio
    async def test_returns_none_for_non_release_url(self):
        async with aiohttp.ClientSession() as session:
            result = await MusicbrainzArtSource().get_art(
                "https://musicbrainz.org/artist/1cf2ae06-bb5e-4256-af6c-e40d406abba5",
                session,
            )

        assert result is None


class TestMakeSession:
    @pytest.mark.asyncio
    async def test_sends_default_user_agent(self):
        received: dict[str, str] = {}

        async def handler(request: web.Request) -> web.Response:
            received["user_agent"] = request.headers.get("User-Agent", "")
            return web.Response()

        app = web.Application()
        app.router.add_get("/", handler)
        async with TestClient(TestServer(app)) as client:
            async with make_session() as session:
                await session.get(f"http://127.0.0.1:{client.server.port}/")

        assert received["user_agent"].startswith("beets-flask/")
        assert "github.com/pSpitzner/beets-flask" in received["user_agent"]

    @pytest.mark.asyncio
    async def test_applies_default_timeout(self):
        async with make_session() as session:
            assert session.timeout.total == 10


class TestFileArtSourceGetArt:
    audio_dir = Path(__file__).resolve().parents[2] / "data" / "audio"

    @pytest.mark.asyncio
    async def test_returns_embedded_art(self, tmp_path):
        cover = (self.audio_dir / "cover.png").read_bytes()
        audio = tmp_path / "track.mp3"
        shutil.copy(self.audio_dir / "test.mp3", audio)
        mediafile = MediaFile(str(audio))
        mediafile.images = [Image(data=cover)]
        mediafile.save()

        async with aiohttp.ClientSession() as session:
            result = await FileArtSource().get_art(f"file://{tmp_path}", session)

        assert result == ArtResult.from_data(cover, "image/png")

    @pytest.mark.asyncio
    async def test_returns_none_for_audio_without_embedded_art(self, tmp_path):
        audio = tmp_path / "track.mp3"
        shutil.copy(self.audio_dir / "test.mp3", audio)
        mediafile = MediaFile(str(audio))
        mediafile.images = []
        mediafile.save()

        async with aiohttp.ClientSession() as session:
            result = await FileArtSource().get_art(f"file://{tmp_path}", session)

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_missing_folder(self, tmp_path):
        async with aiohttp.ClientSession() as session:
            result = await FileArtSource().get_art(
                f"file://{tmp_path / 'does-not-exist'}", session
            )

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_folder_without_audio(self, tmp_path):
        (tmp_path / "notes.txt").write_text("hello")

        async with aiohttp.ClientSession() as session:
            result = await FileArtSource().get_art(f"file://{tmp_path}", session)

        assert result is None


class FakeSigner:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def sign(
        self, uri: str, http_method: str = "GET"
    ) -> tuple[str, dict[str, str], None]:
        return uri, {"Authorization": "OAuth signed-test"}, None


class TestDiscogsArtSourceGetArt:
    release_id = "249504"
    url = f"https://www.discogs.com/release/{release_id}"

    async def get_art(self, handler, url=None):
        """Call ``get_art`` against a loopback server serving ``handler``."""
        app = web.Application()
        app.router.add_get(f"/releases/{self.release_id}", handler)
        async with TestClient(TestServer(app)) as client:
            source = DiscogsArtSource()
            source.api_base = f"http://127.0.0.1:{client.server.port}"  # type: ignore[misc]
            return await source.get_art(url or self.url, client.session)

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            (
                {"images": [{"uri": "full", "uri150": "thumb"}]},
                ArtResult.from_urls(["thumb", "full"]),
            ),
            ({"images": [{"uri": "full"}]}, ArtResult.from_urls(["full"])),
            (
                {
                    "images": [
                        {"uri": "first", "uri150": "first-150"},
                        {"uri": "second", "uri150": "second-150"},
                    ]
                },
                ArtResult.from_urls(["first-150", "first"]),
            ),
            ({"images": []}, None),
            ({"images": [{"uri": None, "uri150": ""}]}, None),
            ({"images": [{"uri": 42}]}, None),
            ({"images": [{"uri1000": "x"}]}, None),
        ],
    )
    @pytest.mark.asyncio
    async def test_image_payloads(self, payload, expected):
        async def release(request: web.Request) -> web.Response:
            return web.json_response(payload)

        assert await self.get_art(release) == expected

    def test_uses_discogs_api_base(self):
        assert DiscogsArtSource.api_base == "https://api.discogs.com"

    @pytest.mark.asyncio
    async def test_returns_none_on_http_error(self):
        async def release(request: web.Request) -> web.Response:
            return web.Response(status=404)

        assert await self.get_art(release) is None

    @pytest.mark.parametrize(
        ("response", "error"),
        [
            ({"text": "oops"}, aiohttp.ClientError),
            (
                {"text": "not-json", "content_type": "application/json"},
                json.JSONDecodeError,
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_errors_propagate_to_caller(self, response, error):
        async def release(request: web.Request) -> web.Response:
            return web.Response(**response)

        with pytest.raises(error):
            await self.get_art(release)

    @pytest.mark.parametrize(
        ("token", "expected"),
        [("test-token", "Discogs token=test-token"), ("", "")],
    )
    @pytest.mark.asyncio
    async def test_authorization_header(self, monkeypatch, token, expected):
        monkeypatch.setattr(
            "beets_flask.extensions.providers.discogs._discogs_config",
            lambda key, default="": token if key == "user_token" else default,
        )
        received: dict[str, str] = {}

        async def release(request: web.Request) -> web.Response:
            received["authorization"] = request.headers.get("Authorization", "")
            return web.json_response({"images": []})

        await self.get_art(release)

        assert received["authorization"] == expected

    @pytest.mark.asyncio
    async def test_oauth1_authorization_header(self, monkeypatch, tmp_path):
        tokenfile = tmp_path / "discogs_token.json"
        tokenfile.write_text(
            json.dumps({"token": "access-token", "secret": "access-secret"})
        )
        monkeypatch.setattr(
            discogs_module.DiscogsAuth,
            "_tokenfile",
            staticmethod(lambda: tokenfile),
        )
        monkeypatch.setitem(discogs_module.__dict__, "API_KEY", "consumer-key")
        monkeypatch.setitem(discogs_module.__dict__, "API_SECRET", "consumer-secret")
        monkeypatch.setitem(discogs_module.__dict__, "OAuth1Client", FakeSigner)
        received: dict[str, str] = {}

        async def release(request: web.Request) -> web.Response:
            received["authorization"] = request.headers.get("Authorization", "")
            return web.json_response({"images": [{"uri": "full", "uri150": "thumb"}]})

        assert await self.get_art(release) == ArtResult.from_urls(["thumb", "full"])
        assert received["authorization"] == "OAuth signed-test"


class TestBandcampArtSourceGetArt:
    async def get_art(self, body, status=200):
        async def page(request: web.Request) -> web.Response:
            return web.Response(text=body, status=status)

        app = web.Application()
        app.router.add_get("/album/x", page)
        async with TestClient(TestServer(app)) as client:
            return await BandcampArtSource().get_art(
                f"http://127.0.0.1:{client.server.port}/album/x", client.session
            )

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            (
                (
                    '{"@id": "https://x.bandcamp.com/album/y", '
                    '"image": ["https://f4.bcbits.com/img/a1802951586_10.jpg"]}'
                ),
                "https://f4.bcbits.com/img/a1802951586_4.jpg",
            ),
            (
                (
                    '{"@id": "https://x.bandcamp.com/album/y", '
                    '"inAlbum": {"image": "https://f4.bcbits.com/img/a1_16.jpg"}}'
                ),
                "https://f4.bcbits.com/img/a1_4.jpg",
            ),
            ('{"@id": "https://x.bandcamp.com/album/y"}', None),
            ("<html>no metadata</html>", None),
        ],
    )
    @pytest.mark.asyncio
    async def test_parses_page_metadata(self, body, expected):
        result = await self.get_art(body)

        assert result == (ArtResult.from_url(expected) if expected else None)

    @pytest.mark.asyncio
    async def test_returns_none_on_http_error(self):
        assert await self.get_art("", status=404) is None
