"""Compose the API and frontend routers without changing their URL prefixes."""

from fastapi import APIRouter, FastAPI

from .art_preview import art_router
from .config import config_router
from .db_models import register_state_models
from .exception import error_router
from .file_upload import file_upload_router
from .frontend import frontend_router
from .inbox import inbox_router
from .library import library_router
from .monitor import monitor_router

backend_router = APIRouter(prefix="/api_v1")

for router in (
    art_router,
    config_router,
    error_router,
    file_upload_router,
    inbox_router,
    library_router,
    monitor_router,
):
    backend_router.include_router(router)


def register_routes(app: FastAPI) -> None:
    """Install API routes and preserve both historical frontend mounts."""
    register_state_models(backend_router)
    # The Quart frontend blueprint was nested under /api_v1 and also registered at
    # the root. Keep both paths for existing clients and the SPA deployment.
    backend_router.include_router(frontend_router)
    app.include_router(backend_router)
    app.include_router(frontend_router)


__all__ = ["register_routes"]
