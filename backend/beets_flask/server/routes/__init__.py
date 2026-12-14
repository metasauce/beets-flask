"""Compose the HTTP surface: a JSON API under /api_v1 and the built frontend."""

from importlib.metadata import version
from pathlib import Path
from typing import Any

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

OPENAPI_TAGS = [
    {
        "name": "Artists",
        "description": "Browse artists aggregated from the beets library.",
    },
    {
        "name": "Albums",
        "description": "Browse, update, and delete albums in the beets library.",
    },
    {
        "name": "Items",
        "description": "Browse, update, and delete items in the beets library.",
    },
]


class _ApiFastAPI(FastAPI):
    """FastAPI app that documents only routes using a declared OpenAPI tag."""

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is None:
            schema = super().openapi()
            opted_in = {tag["name"] for tag in self.openapi_tags or []}
            schema["paths"] = {
                path: operations
                for path, operations in schema["paths"].items()
                if any(
                    opted_in.intersection(operation.get("tags", ()))
                    for operation in operations.values()
                    if isinstance(operation, dict)
                )
            }
            self.openapi_schema = schema
        return self.openapi_schema


def register_routes(app: FastAPI) -> None:
    """Mount the API at ``/api_v1`` as a sub-app and serve the built frontend."""
    api = _ApiFastAPI(
        version=version("beets-flask"),
        default_response_class=JSONResponse,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
        openapi_tags=OPENAPI_TAGS,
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
