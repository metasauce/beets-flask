"""Functional tests for the Discogs auth provider."""

import json
from types import SimpleNamespace
from typing import ClassVar

import confuse
import pytest

from beets_flask.extensions.auth import OAuth1Data
from beets_flask.extensions.providers import discogs as discogs_module
from beets_flask.extensions.providers.discogs import DiscogsAuth

AUTH_URL = "https://www.discogs.com/oauth/authorize?oauth_token=request-token"
STATE = OAuth1Data(request_token="request-token", request_secret="request-secret")


class FakeClient:
    authorize_error: ClassVar[Exception | None] = None
    access_error: ClassVar[Exception | None] = None

    def __init__(self, *args, **kwargs) -> None:
        pass

    def get_authorize_url(self) -> tuple[str, str, str]:
        if self.authorize_error is not None:
            raise self.authorize_error
        return "request-token", "request-secret", AUTH_URL

    def get_access_token(self, verifier: str) -> tuple[str, str]:
        if self.access_error is not None:
            raise self.access_error
        return "access-token", "access-secret"


@pytest.fixture
def auth_env(monkeypatch, tmp_path) -> SimpleNamespace:
    root = confuse.Configuration("test", read=False)
    root.add({"plugins": ["discogs"]})
    fake_config = SimpleNamespace(
        beets_config=root,
        get_beets_config_path=lambda: tmp_path / "config.yaml",
    )
    monkeypatch.setattr(discogs_module, "get_config", lambda: fake_config)
    monkeypatch.setitem(discogs_module.__dict__, "USER_AGENT", "beets-test")
    monkeypatch.setitem(discogs_module.__dict__, "API_KEY", "key")
    monkeypatch.setitem(discogs_module.__dict__, "API_SECRET", "secret")
    monkeypatch.setitem(discogs_module.__dict__, "Client", FakeClient)
    monkeypatch.setattr(discogs_module.beets_plugins, "find_plugins", lambda: [])
    FakeClient.authorize_error = None
    FakeClient.access_error = None
    return SimpleNamespace(root=root, tmp_path=tmp_path)


def test_start_authentication(auth_env):
    state, url = DiscogsAuth().start_authentication()

    assert state == STATE
    assert url == AUTH_URL


def test_start_authentication_wraps_errors(auth_env):
    FakeClient.authorize_error = ValueError("discogs down")

    with pytest.raises(RuntimeError, match="discogs down"):
        DiscogsAuth().start_authentication()


def test_complete_authentication(auth_env):
    assert DiscogsAuth().complete_authentication(STATE, " verifier-code ") is True

    tokenfile = auth_env.tmp_path / "discogs_token.json"
    assert json.loads(tokenfile.read_text()) == {
        "token": "access-token",
        "secret": "access-secret",
    }


@pytest.mark.parametrize("code", [None, "", "   "])
def test_complete_authentication_requires_code(auth_env, code):
    with pytest.raises(RuntimeError, match="verification code"):
        DiscogsAuth().complete_authentication(STATE, code)


def test_complete_authentication_wraps_errors(auth_env):
    FakeClient.access_error = ValueError("bad code")

    with pytest.raises(RuntimeError, match="bad code"):
        DiscogsAuth().complete_authentication(STATE, "verifier-code")

    assert not (auth_env.tmp_path / "discogs_token.json").exists()


def test_is_authenticated_without_credentials(auth_env):
    assert DiscogsAuth().is_authenticated() is False


def test_is_authenticated_with_tokenfile(auth_env):
    (auth_env.tmp_path / "discogs_token.json").write_text("{}")

    assert DiscogsAuth().is_authenticated() is True


def test_is_authenticated_with_user_token(auth_env):
    auth_env.root.add({"discogs": {"user_token": "user-token"}})

    assert DiscogsAuth().is_authenticated() is True


@pytest.mark.parametrize(("plugins", "expected"), [(["discogs"], True), ([], False)])
def test_is_enabled(monkeypatch, tmp_path, plugins, expected):
    root = confuse.Configuration("test", read=False)
    root.add({"plugins": plugins})
    fake_config = SimpleNamespace(
        beets_config=root,
        get_beets_config_path=lambda: tmp_path / "config.yaml",
    )
    monkeypatch.setattr(discogs_module, "get_config", lambda: fake_config)

    assert DiscogsAuth.is_enabled() is expected
