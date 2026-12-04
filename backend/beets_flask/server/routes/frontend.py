"""The glue between the compiled vite frontend and our backend."""

from pathlib import Path

from fastapi import APIRouter, Request
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse

frontend_router = APIRouter()


@frontend_router.get("/", name="frontend_root")
async def frontend_root(request: Request):
    """Serve the SPA entry point for the root URL."""
    return _index(request)


@frontend_router.get("/{path:path}", name="frontend_path")
async def frontend_path(path: str, request: Request):
    """Serve a built file, or fall back to the SPA for client-side routes."""
    # API paths must never fall back to the SPA: an unknown endpoint is a 404,
    # not index.html.
    if request.url.path.startswith("/api_v1"):
        raise HTTPException(status_code=404)

    root = _dist_dir(request)
    target = (root / path).resolve()
    if target.is_relative_to(root) and target.is_file():
        return _serve(target)
    return _index(request)


def _dist_dir(request: Request) -> Path:
    return Path(request.app.state.config["FRONTEND_DIST_DIR"]).resolve()


def _index(request: Request) -> FileResponse:
    index = _dist_dir(request) / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=404)
    return _serve(index)


def _serve(path: Path) -> FileResponse:
    response = FileResponse(path)
    response.headers["Cache-Control"] = "no-cache"
    return response
