"""Compose the API and frontend routers without changing their URL prefixes."""

from fastapi import APIRouter, Depends, FastAPI

from .art_preview import art_router
from .config import config_router
from .db_models import register_state_models
from .deps import scoped_session
from .exception import error_router
from .file_upload import file_upload_router
from .frontend import frontend_router
from .inbox import inbox_router
from .library import library_router
from .monitor import monitor_router

# Every API request drops its scoped database session on the way out.
backend_router = APIRouter(prefix="/api_v1", dependencies=[Depends(scoped_session)])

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
    """Install the API under ``/api_v1`` and mount the SPA at the root."""
    register_state_models(backend_router)
    app.include_router(backend_router)
    app.include_router(frontend_router)


__all__ = ["register_routes"]
