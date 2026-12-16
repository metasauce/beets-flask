"""Unit tests for the Plex auth provider."""

import sys
from types import SimpleNamespace

import pytest
from beets import plugins as beets_plugins

from beets_flask.extensions.auth import PinData
from beets_flask.extensions.providers import plexupdate as plexupdate_module
from beets_flask.extensions.providers.plexupdate import PlexAuth

AUTH_URL = "https://app.plex.tv/auth#?"


class FakeSession:
    """Minimal stand-in for the beets plexupdate session."""

    def __init__(self, token: str | None = None) -> None:
        self.token = token
        self.client_id = "client-id"
        self.pin = {"id": 42, "code": "auth-code"}
        self.pin_response: dict[str, object] = {}
        self.saved_token: dict[str, str] | None = None
        self.requested_url: str | None = None
        self.create_error: Exception | None = None
        self.request_error: Exception | None = None

    def create_pin(self) -> dict[str, object]:
        if self.create_error is not None:
            raise self.create_error
        return self.pin

    def request(self, method: str, url: str) -> SimpleNamespace:
        self.requested_url = url
        if self.request_error is not None:
            raise self.request_error
        return SimpleNamespace(json=lambda: self.pin_response)

    def save_token(self, token: dict[str, str]) -> None:
        self.saved_token = token


class FakePlugin:
    """Minimal stand-in for beets' ``PlexUpdate`` plugin."""

    def __init__(self, session: FakeSession) -> None:
        self.api = SimpleNamespace(session=session)


@pytest.fixture
def fake_plugin(monkeypatch) -> FakePlugin:
    """Replace ``PlexAuth.plex_plugin`` with a fake plugin instance."""
    plugin = FakePlugin(FakeSession())
    monkeypatch.setattr(PlexAuth, "plex_plugin", classmethod(lambda cls: plugin))
    return plugin


@pytest.fixture
def no_plugin(monkeypatch):
    """Make the Plex plugin unavailable."""
    monkeypatch.setattr(PlexAuth, "plex_plugin", classmethod(lambda cls: None))


class TestPlexAuth:
    def test_start_authentication_returns_pin_and_url(self, fake_plugin):
        state, url = PlexAuth().start_authentication()

        assert state == PinData(pin_id=42)
        assert url.startswith(AUTH_URL)
        assert "clientID=client-id" in url
        assert "code=auth-code" in url

    def test_start_authentication_raises_without_plugin(self, no_plugin):
        with pytest.raises(RuntimeError, match="not enabled"):
            PlexAuth().start_authentication()

    def test_complete_authentication_pending(self, fake_plugin):
        assert PlexAuth().complete_authentication(PinData(pin_id=42)) is False
        session = fake_plugin.api.session
        assert session.requested_url == f"{plexupdate_module.PLEX_API}/pins/42"
        assert session.saved_token is None

    def test_complete_authentication_saves_token(self, fake_plugin):
        session = fake_plugin.api.session
        session.pin_response = {"authToken": "plex-token"}

        assert PlexAuth().complete_authentication(PinData(pin_id=42)) is True
        assert session.saved_token == {"X-Plex-Token": "plex-token"}

    def test_complete_authentication_wraps_provider_errors(self, fake_plugin):
        fake_plugin.api.session.request_error = ValueError("plex down")

        with pytest.raises(RuntimeError, match="plex down"):
            PlexAuth().complete_authentication(PinData(pin_id=42))

    def test_complete_authentication_raises_without_plugin(self, no_plugin):
        with pytest.raises(RuntimeError, match="not enabled"):
            PlexAuth().complete_authentication(PinData(pin_id=42))

    def test_is_authenticated_true_with_token(self, monkeypatch):
        plugin = FakePlugin(FakeSession(token="plex-token"))
        monkeypatch.setattr(PlexAuth, "plex_plugin", classmethod(lambda cls: plugin))

        assert PlexAuth().is_authenticated() is True

    def test_is_authenticated_false_without_token(self, fake_plugin):
        assert PlexAuth().is_authenticated() is False

    def test_is_authenticated_false_without_plugin(self, no_plugin):
        assert PlexAuth().is_authenticated() is False

    def test_plex_plugin_lookup(self, monkeypatch):
        class FakePlexPlugin:
            pass

        plugin = FakePlexPlugin()
        monkeypatch.setitem(plexupdate_module.__dict__, "PlexUpdate", FakePlexPlugin)

        monkeypatch.setattr(beets_plugins, "find_plugins", lambda: [object(), plugin])
        assert PlexAuth.plex_plugin() is plugin

        monkeypatch.setattr(beets_plugins, "find_plugins", lambda: [object()])
        assert PlexAuth.plex_plugin() is None

    def test_plex_plugin_returns_none_when_not_installed(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "beetsplug.plexupdate", None)

        assert PlexAuth.plex_plugin() is None
