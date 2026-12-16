"""Auth extension: generic authentication support for plugins that need it.

Some plugins need authentication to access their API, e.g. tidal needs you to
run `beet tidal --auth`. Providers implement an interactive browser login:
either an OAuth PKCE redirect flow, an OAuth1 verifier-code flow, or a PIN
flow that polls the service until the user approves access.
"""

from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class FlowState(BaseModel):
    """Base model for JSON-serializable auth flow state."""

    model_config = ConfigDict(frozen=True)


class PkceData(FlowState):
    """Sensitive PKCE flow state (RFC 7636).

    ``code_verifier`` redeems the authorization code and ``state`` binds the
    redirect to the flow (CSRF). Persist both server-side between the two
    steps; never send them to the client.
    """

    code_verifier: str
    state: str


class OAuth1Data(FlowState):
    """Sensitive OAuth1 request-token state.

    ``request_token`` and ``request_secret`` authorize the OAuth1 handshake
    and are exchanged with the user's verifier code. Persist both server-side
    between the two steps; never send them to the client.
    """

    request_token: str
    request_secret: str


class PinData(FlowState):
    """Flow state for a PIN login; ``pin_id`` is polled until access is granted."""

    pin_id: int


class AuthExtension[StateT: FlowState](ABC):
    """Interface for an authentication extension.

    A browser login happens in two steps:

    1. :meth:`start_authentication` returns the flow state and the URL the
       user must visit. The caller stores the state server-side and gives the
       client only an opaque id.
    2. :meth:`complete_authentication` advances the flow. For PKCE, pass the
       redirect URL with the authorization code; for OAuth1, pass the verifier
       code. For PIN, it returns ``False`` until the user approves, then
       ``True`` once credentials are stored.

    The extension does not persist state itself, the caller is responsible for storing
    it server-side between the two steps.
    """

    name: ClassVar[str]
    flow_state_type: ClassVar[type[FlowState]]

    @classmethod
    @abstractmethod
    def is_enabled(cls) -> bool:
        """Return whether the provider is available."""

    @abstractmethod
    def is_authenticated(self) -> bool:
        """Return whether the user is authenticated."""

    @abstractmethod
    def start_authentication(self) -> tuple[StateT, str]:
        """Return the flow state and the URL to visit."""

    @abstractmethod
    def complete_authentication(
        self, flow_state: StateT, redirect_url: str | None = None
    ) -> bool:
        """Advance the flow; return True once authentication has completed."""
