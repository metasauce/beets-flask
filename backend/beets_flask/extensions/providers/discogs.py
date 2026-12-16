"""Art and auth providers for Discogs."""

import json
import re
from pathlib import Path
from typing import ClassVar

from beets import plugins as beets_plugins
from confuse import ConfigError, Filename
lazy import aiohttp

# Discogs is an optional beets extra; lazy catches the ImportError on access.
lazy from beetsplug.discogs import (
    API_KEY,
    API_SECRET,
    USER_AGENT,
    Client,
    DiscogsPlugin,
)
lazy from oauthlib.oauth1 import Client as OAuth1Client

from beets_flask.config import get_config
from beets_flask.extensions.art import ArtResult, ArtSource
from beets_flask.logger import log

from .. import AuthExtension, OAuth1Data

# Anchored via `match` (start of URL), so a matching host cannot be
# smuggled in via a subdomain, path segment, or query parameter.
_DISCOGS_RELEASE_URL = re.compile(
    r"https?://(?:www\.)?discogs\.com(?::\d+)?"
    r"/(?:[^/?#]+/)?release/(\d+)(?:-[^/?#]*)?/?(?:[?#]|$)",
    re.IGNORECASE,
)


class DiscogsArtSource(ArtSource):
    """Resolve cover art for Discogs release URLs via the Discogs API.

    See https://www.discogs.com/developers

    Requests are authenticated with a configured ``discogs.user_token`` or
    with the OAuth1 token saved by the auth extension's Discogs flow.
    """

    name: ClassVar[str] = "discogs"
    priority: ClassVar[int] = 10
    api_base: ClassVar[str] = "https://api.discogs.com"

    def matches(self, url: str) -> bool:
        return _release_id(url) is not None

    async def get_art(
        self, url: str, session: aiohttp.ClientSession
    ) -> ArtResult | None:
        release_id = _release_id(url)
        if release_id is None:
            return None

        request_url = f"{self.api_base}/releases/{release_id}"
        headers = _discogs_auth_headers(request_url)

        async with session.get(request_url, headers=headers) as response:
            if response.status != 200:
                log.info(
                    "Discogs API returned status %s for release %s",
                    response.status,
                    release_id,
                )
                return None
            data = await response.json()

        images = data.get("images", [])
        if not images:
            return None

        # The first image is the primary cover.
        # `uri150` is a small thumbnail
        image = images[0]
        candidates = [
            candidate
            for candidate in (image.get("uri150"), image.get("uri"))
            if isinstance(candidate, str) and candidate
        ]
        return ArtResult.from_urls(candidates) if candidates else None


class DiscogsAuth(AuthExtension[OAuth1Data]):
    """Authenticate with Discogs via OAuth1, mirroring beets' discogs plugin.

    Fetch a request token, send the user to Discogs to authorize it, then
    exchange the verifier code for an access token saved to the token file.
    """

    name: ClassVar[str] = "discogs"
    flow_state_type = OAuth1Data

    @classmethod
    def is_enabled(cls) -> bool:
        beets_config = get_config().beets_config
        try:
            disabled = beets_config["disabled_plugins"].as_str_seq()
        except ConfigError:
            disabled = []
        plugins = beets_config["plugins"].as_str_seq()
        return "discogs" in plugins and "discogs" not in disabled

    def is_authenticated(self) -> bool:
        return bool(_discogs_config("user_token")) or self._tokenfile().is_file()

    def start_authentication(self) -> tuple[OAuth1Data, str]:
        self._require_enabled()
        try:
            token, secret, url = self._client().get_authorize_url()
        except Exception as err:
            raise RuntimeError(f"Discogs authentication failed: {err}") from err
        return OAuth1Data(request_token=token, request_secret=secret), url

    def complete_authentication(
        self, flow_state: OAuth1Data, redirect_url: str | None = None
    ) -> bool:
        """Exchange the verifier code (passed as ``redirect_url``) for a token."""
        code = (redirect_url or "").strip()
        if not code:
            raise RuntimeError("Missing verification code.")
        self._require_enabled()

        try:
            client = self._client(flow_state.request_token, flow_state.request_secret)
            token, secret = client.get_access_token(code)
        except Exception as err:
            raise RuntimeError(f"Discogs authentication failed: {err}") from err

        self._tokenfile().write_text(json.dumps({"token": token, "secret": secret}))
        for plugin in beets_plugins.find_plugins():
            if isinstance(plugin, DiscogsPlugin):
                plugin.setup()
        return True

    def _require_enabled(self) -> None:
        if not self.is_enabled():
            raise RuntimeError("The Discogs plugin is not enabled.")

    @staticmethod
    def _tokenfile() -> Path:
        beets_config = get_config().beets_config
        default = (
            Path(get_config().get_beets_config_path()).parent / "discogs_token.json"
        )
        tokenfile = beets_config["discogs"]["tokenfile"].get(
            Filename(default, in_app_dir=True)
        )
        return Path(tokenfile)

    @staticmethod
    def _client(token: str | None = None, secret: str | None = None) -> Client:
        return Client(
            USER_AGENT,
            _discogs_config("apikey", API_KEY),
            _discogs_config("apisecret", API_SECRET),
            token=token,
            secret=secret,
        )


def _discogs_config(key: str, default: str = "") -> str:
    """Read a value from the beets ``discogs`` config, falling back to default."""
    return get_config().beets_config["discogs"][key].get(default)  # type: ignore[call-overload]


def _discogs_auth_headers(url: str) -> dict[str, str]:
    """Return Discogs auth headers for ``url``, or empty headers if unavailable."""
    if user_token := _discogs_config("user_token"):
        return {"Authorization": f"Discogs token={user_token}"}

    try:
        token_data = json.loads(DiscogsAuth._tokenfile().read_text())
        signer = OAuth1Client(
            _discogs_config("apikey", API_KEY),
            client_secret=_discogs_config("apisecret", API_SECRET),
            resource_owner_key=token_data["token"],
            resource_owner_secret=token_data["secret"],
        )
    except OSError, ValueError, KeyError, TypeError:
        return {}
    return dict(signer.sign(url, http_method="GET")[1])


def _release_id(url: str) -> str | None:
    """Return the release id for a Discogs release URL, else None."""
    match = _DISCOGS_RELEASE_URL.match(url)
    return match.group(1) if match else None
