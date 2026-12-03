"""Request-local compatibility context for the migrated Quart routes.

Quart exposed ``request`` and ``g`` as implicit context-local globals. FastAPI
normally injects a ``Request`` argument, but threading that through every existing
handler would make the port much larger. These narrow proxies keep the old call
sites working while ``ContextVar`` keeps state isolated across concurrent requests.
"""

from __future__ import annotations

import json
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from starlette.exceptions import HTTPException

if TYPE_CHECKING:
    from beets.library import Library
    from starlette.datastructures import URL, Headers, QueryParams
    from starlette.requests import Request


@dataclass(slots=True)
class LibraryState:
    """The beets library attached by the library router for one request."""

    lib: Library | None = None


_request: ContextVar[Request] = ContextVar("request")
_library_state: ContextVar[LibraryState] = ContextVar("library_state")


class RequestProxy:
    """Expose only Quart-style request attributes still used by route helpers.

    Quart made request data available through a module-level proxy. Keeping this
    adapter narrow avoids changing those handlers to accept an injected
    ``starlette.requests.Request`` while making supported access explicit.
    """

    @property
    def args(self) -> QueryParams:
        return _request.get().query_params

    @property
    def headers(self) -> Headers:
        return _request.get().headers

    @property
    def method(self) -> str:
        return _request.get().method

    @property
    def path(self) -> str:
        request = _request.get()
        return request.scope.get("original_path", request.url.path)

    @property
    def url(self) -> URL:
        return _request.get().url

    def url_for(self, name: str, **path_params: Any) -> URL:
        return _request.get().url_for(name, **path_params)

    def stream(self):
        return _request.get().stream()

    async def get_json(self):
        """Read JSON and retain Quart's 400/415 errors for existing clients."""
        request = _request.get()
        media_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
        if media_type != "application/json" and not media_type.endswith("+json"):
            raise HTTPException(
                status_code=415,
                detail="Did not attempt to load JSON data because the request "
                "Content-Type was not 'application/json'.",
            )
        try:
            return await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise HTTPException(
                status_code=400,
                detail=(
                    "The browser (or proxy) sent a request that this server "
                    "could not understand."
                ),
            ) from exc


class LibraryStateProxy:
    """Provide the small ``g.lib`` interface previously supplied by Quart.

    FastAPI dependencies attach the library before a library handler runs; the
    surrounding request middleware resets this state after every response.
    """

    @property
    def lib(self) -> Library:
        return cast("Library", _library_state.get().lib)

    @lib.setter
    def lib(self, value: Library | None) -> None:
        _library_state.get().lib = value


request = RequestProxy()
g = LibraryStateProxy()


def set_request(request_obj: Request) -> Token[Request]:
    """Install the current request while FastAPI runs the route handler."""
    return _request.set(request_obj)


def reset_request(token) -> None:
    """Restore the prior context so concurrent requests cannot share state."""
    _request.reset(token)


def new_library_state() -> Token[LibraryState]:
    """Start empty ``g`` state for the next request."""
    return _library_state.set(LibraryState())


def reset_library_state(token) -> None:
    """Discard request-local library state after response handling."""
    _library_state.reset(token)
