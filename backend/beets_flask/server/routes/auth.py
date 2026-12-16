"""Auth endpoints for the frontend.

Exposes the registered auth extensions (see `beets_flask.extensions.providers`)
to the frontend: checking which providers are available and running the
authentication flows.
"""

from typing import Literal, TypedDict, cast

from fastapi import APIRouter, Body

from beets_flask.extensions.auth import (
    AuthExtension,
    FlowState,
    PinData,
    PkceData,
)
from beets_flask.extensions.providers import AUTH_EXTENSIONS
from beets_flask.redis import delete, peek, store
from beets_flask.server.exceptions import InvalidUsageError
lazy from beets_flask.extensions.providers import AuthProvider

auth_router = APIRouter(prefix="/auth")


class AuthProviderStatus(TypedDict):
    name: str
    authenticated: bool


@auth_router.get("/providers")
def get_providers() -> list[AuthProviderStatus]:
    """List all registered auth providers with their authentication status."""
    providers: list[AuthProviderStatus] = [
        {
            "name": ext.name,
            "authenticated": ext.is_authenticated(),
        }
        for ext in _get_auth_extensions()
    ]
    return providers


class AuthFlow(TypedDict):
    """In-progress auth flow handed to the client (see ``AuthExtension``)."""

    url: str
    flow_id: str
    flow_type: Literal["pkce", "pin", "oauth1"]


@auth_router.get("/{name}/url")
def get_authentication_url(name: str) -> AuthFlow:
    """Start the auth flow for ``name``.

    Returns the URL the user must visit together with an opaque ``flow_id``
    that must be passed back to the ``complete`` endpoint. The sensitive
    flow state stays in the server-side store.
    """
    ext = _get_auth_extension(name)
    try:
        flow_state, url = ext.start_authentication()
    except RuntimeError as err:
        raise InvalidUsageError(str(err)) from err
    flow_id = store(flow_state.model_dump())
    flow_type: Literal["pkce", "pin", "oauth1"]
    if isinstance(flow_state, PkceData):
        flow_type = "pkce"
    elif isinstance(flow_state, PinData):
        flow_type = "pin"
    else:
        flow_type = "oauth1"
    return {"url": url, "flow_id": flow_id, "flow_type": flow_type}


@auth_router.post("/{name}/complete")
def complete_authentication(
    name: str,
    redirect_url: str | None = Body(default=None),
    flow_id: str | None = Body(default=None),
) -> dict[str, bool]:
    """Complete or poll the auth flow for ``name``.

    The request body must contain the ``flow_id`` returned by the ``url``
    endpoint. PKCE flows also require the ``redirect_url`` and OAuth1 flows
    the verifier code in that field; PIN flows return
    ``{"authenticated": False}`` until the user grants access.
    """
    ext = _get_auth_extension(name)

    if not flow_id:
        raise InvalidUsageError("Missing required parameter 'flow_id'.")
    if ext.flow_state_type is not PinData and not redirect_url:
        raise InvalidUsageError("Missing required parameter 'redirect_url'.")

    stored_state = peek(flow_id)
    if stored_state is None:
        raise InvalidUsageError(
            "Auth flow not found or expired. Please start a new flow."
        )

    try:
        flow_state = ext.flow_state_type.model_validate(stored_state)
    except ValueError as err:
        raise InvalidUsageError(f"Invalid stored flow data: {err}") from err

    try:
        completed = cast(AuthExtension[FlowState], ext).complete_authentication(
            flow_state, redirect_url
        )
    except RuntimeError as err:
        raise InvalidUsageError(str(err)) from err
    if not completed:
        return {"authenticated": False}
    delete(flow_id)
    return {"authenticated": True}


def _get_auth_extensions() -> list[AuthProvider]:
    """Return the enabled auth extensions from the registry."""
    return [ext for ext in AUTH_EXTENSIONS if ext.is_enabled()]


def _get_auth_extension(name: str) -> AuthProvider:
    """Return the auth extension with the given name, or raise an exception."""
    for ext in _get_auth_extensions():
        if ext.name == name:
            return ext
    raise InvalidUsageError(f"No auth provider found with name '{name}'.")
