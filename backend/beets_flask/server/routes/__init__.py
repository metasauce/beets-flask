"""Compose the HTTP surface: a JSON API under /api_v1 and the built frontend."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from beets_flask.server.responses import JSONResponse

from .art_preview import art_router
from .beets import beets_router
from .config import config_router
from .db_models import register_state_models
from .exception import register_exception_handlers
from .file_upload import file_upload_router
from .frontend import frontend_router
from .inbox import inbox_router
from .library import library_router
from .monitor import monitor_router


def register_routes(app: FastAPI) -> None:
    """Mount the API at ``/api_v1`` as a sub-app and serve the built frontend."""
    api = FastAPI(
        default_response_class=JSONResponse,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        max_body_size=app.state.config.MAX_CONTENT_LENGTH,
    )
    register_exception_handlers(api)

    for router in (
        art_router,
        beets_router,
        config_router,
        file_upload_router,
        inbox_router,
        library_router,
        monitor_router,
    ):
        api.include_router(router)

    register_state_models(api)
    app.mount("/api_v1", api)

    assets = Path(app.state.config["FRONTEND_DIST_DIR"]) / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    app.include_router(frontend_router)


__all__ = ["register_routes"]
