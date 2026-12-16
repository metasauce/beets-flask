"""Tests for the auth endpoints."""

from typing import ClassVar

import pytest

from beets_flask.extensions.auth import (
    AuthExtension,
    FlowState,
    OAuth1Data,
    PinData,
    PkceData,
)
from beets_flask.server.routes import auth as auth_routes

PKCE = PkceData(code_verifier="verifier", state="state")
PIN = PinData(pin_id=1)
OAUTH1 = OAuth1Data(request_token="request-token", request_secret="request-secret")


class FakeAuth[StateT: FlowState](AuthExtension[StateT]):
    """Deterministic stand-in for a real auth provider."""

    name: ClassVar[str] = "fake"
    initial_state: ClassVar[StateT]
    completed_with: tuple[StateT, str | None] | None = None
    fail_complete: bool = False
    pending_complete: bool = False

    @classmethod
    def is_enabled(cls) -> bool:
        return True

    def is_authenticated(self) -> bool:
        return False

    def start_authentication(self) -> tuple[StateT, str]:
        return self.initial_state, "https://example.com/authorize"

    def complete_authentication(
        self, flow_state: StateT, redirect_url: str | None = None
    ) -> bool:
        if self.fail_complete:
            raise RuntimeError("Invalid redirect URL")
        self.completed_with = (flow_state, redirect_url)
        return not self.pending_complete


class FakePkceAuth(FakeAuth[PkceData]):
    flow_state_type = PkceData
    initial_state: ClassVar[PkceData] = PKCE


class FakeOAuth1Auth(FakeAuth[OAuth1Data]):
    flow_state_type = OAuth1Data
    initial_state: ClassVar[OAuth1Data] = OAUTH1


@pytest.fixture
def fake_auth(monkeypatch) -> FakePkceAuth:
    auth = FakePkceAuth()
    monkeypatch.setattr(auth_routes, "AUTH_EXTENSIONS", [auth])
    return auth


@pytest.mark.asyncio
class TestAuthProviders:
    async def test_lists_provider_status(self, client, fake_auth):
        response = await client.get("/api_v1/auth/providers")

        assert response.status_code == 200
        data = response.json()
        assert data == [{"name": "fake", "authenticated": False}]

    async def test_skips_disabled_providers(self, client, monkeypatch):
        class DisabledFake(FakePkceAuth):
            @classmethod
            def is_enabled(cls) -> bool:
                return False

        monkeypatch.setattr(auth_routes, "AUTH_EXTENSIONS", [DisabledFake()])

        response = await client.get("/api_v1/auth/providers")

        assert response.status_code == 200
        data = response.json()
        assert data == []


@pytest.mark.asyncio
class TestAuthUrl:
    async def test_returns_url_and_flow_id(self, client, fake_auth, fake_redis):
        response = await client.get("/api_v1/auth/fake/url")

        assert response.status_code == 200
        data = response.json()
        assert data["url"] == "https://example.com/authorize"
        assert data["flow_id"]
        assert data["flow_type"] == "pkce"

        # The sensitive flow state is stored server-side, not returned.
        assert "code_verifier" not in data
        assert "state" not in data

    async def test_unknown_provider_returns_400(self, client):
        response = await client.get("/api_v1/auth/does-not-exist/url")

        assert response.status_code == 400

    async def test_returns_oauth1_flow_type(self, client, monkeypatch, fake_redis):
        auth = FakeOAuth1Auth()
        monkeypatch.setattr(auth_routes, "AUTH_EXTENSIONS", [auth])

        response = await client.get("/api_v1/auth/fake/url")

        assert response.status_code == 200
        assert response.json()["flow_type"] == "oauth1"


@pytest.mark.asyncio
class TestAuthComplete:
    async def test_completes_authentication(self, client, fake_auth, fake_redis):
        redirect_url = "https://example.com/callback?code=abc123"

        start = await client.get("/api_v1/auth/fake/url")
        payload = {"redirect_url": redirect_url, "flow_id": start.json()["flow_id"]}

        response = await client.post("/api_v1/auth/fake/complete", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data == {"authenticated": True}
        assert fake_auth.completed_with == (PKCE, redirect_url)

        # The flow is consumed once authentication succeeded.
        replay = await client.post("/api_v1/auth/fake/complete", json=payload)
        assert replay.status_code == 400

    async def test_missing_parameters_returns_400(self, client, fake_auth):
        response = await client.post(
            "/api_v1/auth/fake/complete", json={"redirect_url": "x"}
        )
        assert response.status_code == 400

        response = await client.post(
            "/api_v1/auth/fake/complete", json={"flow_id": "x"}
        )
        assert response.status_code == 400

    async def test_unknown_flow_returns_400(self, client, fake_auth, fake_redis):
        response = await client.post(
            "/api_v1/auth/fake/complete",
            json={"redirect_url": "x", "flow_id": "does-not-exist"},
        )

        assert response.status_code == 400

    async def test_failed_completion_keeps_flow(self, client, fake_auth, fake_redis):
        start = await client.get("/api_v1/auth/fake/url")
        flow_id = start.json()["flow_id"]

        fake_auth.fail_complete = True
        response = await client.post(
            "/api_v1/auth/fake/complete",
            json={
                "redirect_url": "https://example.com/callback?code=bad",
                "flow_id": flow_id,
            },
        )
        assert response.status_code == 400

        fake_auth.fail_complete = False
        response = await client.post(
            "/api_v1/auth/fake/complete",
            json={
                "redirect_url": "https://example.com/callback?code=abc123",
                "flow_id": flow_id,
            },
        )
        assert response.status_code == 200
        assert response.json() == {"authenticated": True}

    async def test_pending_pin_completion_keeps_flow(
        self, client, fake_redis, monkeypatch
    ):
        class PinFake(FakeAuth[PinData]):
            flow_state_type = PinData
            initial_state: ClassVar[PinData] = PIN
            pending_complete = True

        auth = PinFake()
        monkeypatch.setattr(auth_routes, "AUTH_EXTENSIONS", [auth])
        start = await client.get("/api_v1/auth/fake/url")
        assert start.json()["flow_type"] == "pin"
        flow_id = start.json()["flow_id"]
        payload = {"flow_id": flow_id}

        response = await client.post("/api_v1/auth/fake/complete", json=payload)
        assert response.status_code == 200
        assert response.json() == {"authenticated": False}

        auth.pending_complete = False
        response = await client.post("/api_v1/auth/fake/complete", json=payload)
        assert response.status_code == 200
        assert response.json() == {"authenticated": True}
        assert auth.completed_with == (PIN, None)

    async def test_completes_oauth1_authentication(
        self, client, monkeypatch, fake_redis
    ):
        auth = FakeOAuth1Auth()
        monkeypatch.setattr(auth_routes, "AUTH_EXTENSIONS", [auth])
        start = await client.get("/api_v1/auth/fake/url")
        flow_id = start.json()["flow_id"]
        payload = {"redirect_url": "verifier-code", "flow_id": flow_id}

        response = await client.post("/api_v1/auth/fake/complete", json=payload)

        assert response.status_code == 200
        assert response.json() == {"authenticated": True}

        replay = await client.post("/api_v1/auth/fake/complete", json=payload)
        assert replay.status_code == 400

    async def test_unknown_provider_returns_400(self, client):
        response = await client.post(
            "/api_v1/auth/does-not-exist/complete",
            json={"redirect_url": "x", "flow_id": "x"},
        )

        assert response.status_code == 400
