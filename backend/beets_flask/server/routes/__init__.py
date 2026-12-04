"""Compose the HTTP surface: a JSON API under /api_v1 and the built frontend."""

from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from beets_flask.server.responses import JSONResponse

from .art_preview import art_router
from .config import config_router
from .db_models import register_state_models
from .deps import scoped_session
from .exception import register_exception_handlers
from .file_upload import file_upload_router
from .frontend import frontend_router
from .inbox import inbox_router
from .library import library_router
from .monitor import monitor_router


def register_routes(app: FastAPI) -> None:
    """Mount the API at ``/api_v1`` and serve the built frontend.

    The API is a sub-app rather than a set of routers on ``app``. Sharing a
    router with the SPA catch-all stops Starlette from applying
    ``redirect_slashes`` and turns API method misses into 405s from the catch-all.
    """
    api = FastAPI(
        default_response_class=JSONResponse,
        dependencies=[Depends(scoped_session)],
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        max_body_size=app.state.config.MAX_CONTENT_LENGTH,
    )
    register_exception_handlers(api)

    for router in (
        art_router,
        config_router,
        file_upload_router,
        inbox_router,
        library_router,
        monitor_router,
    ):
        api.include_router(router)

    register_state_models(api)
    app.mount("/api_v1", api)

    # Hashed build output is served straight from disk; the SPA fallback in
    # frontend_router only sees what this mount does not match.
    assets = Path(app.state.config["FRONTEND_DIST_DIR"]) / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    app.include_router(frontend_router)


__all__ = ["register_routes"]
