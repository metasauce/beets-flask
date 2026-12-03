"""Some wrapper function around the beets library.

Makes it possible to query and expose items to the frontend.
"""

from typing import TYPE_CHECKING

from beets.ui import _open_library
from fastapi import APIRouter, Depends

from beets_flask.config import get_config
from beets_flask.server.context import g

from .artists import artists_router
from .artwork import artwork_router
from .audio import audio_router
from .metadata import metadata_router
from .resources import resource_router
from .stats import stats_router


async def attach_library() -> None:
    """Attach the beets library to request-local state.

    This FastAPI dependency replaces Quart's ``before_request`` hook. It reuses
    the request's library when its configured path is unchanged, as the previous
    hook did, and runs before any library endpoint reads ``g.lib``.
    """
    config = get_config().beets_config
    if not hasattr(g, "lib") or g.lib is None:
        g.lib = _open_library(config)
    elif str(g.lib.path) != str(config.as_path()):
        g.lib = _open_library(config)


library_router = APIRouter(prefix="/library", dependencies=[Depends(attach_library)])
for router in (
    artwork_router,
    audio_router,
    resource_router,
    stats_router,
    artists_router,
    metadata_router,
):
    library_router.include_router(router)


if TYPE_CHECKING:
    from beets.library import Library

    class LibraryCtx:
        lib: Library
