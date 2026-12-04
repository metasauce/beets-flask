"""Compose the API and frontend routers without changing their URL prefixes."""

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from .art_preview import art_router
from .config import config_router
from .db_models import register_state_models
from .deps import scoped_session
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
    file_upload_router,
    inbox_router,
    library_router,
    monitor_router,
):
    backend_router.include_router(router)


def register_routes(app: FastAPI) -> None:
    """Install the API under ``/api_v1`` and serve the built frontend."""
    register_state_models(backend_router)
    app.include_router(backend_router)

    # Hashed build output is served straight from disk; the SPA fallback in
    # frontend_router only sees what this mount does not match.
    assets = Path(app.state.config["FRONTEND_DIST_DIR"]) / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    app.include_router(frontend_router)


__all__ = ["register_routes"]
