"""The glue between the compiled vite frontend and our backend."""

from pathlib import Path

from fastapi import APIRouter, Request
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse

frontend_router = APIRouter()


@frontend_router.get("/", name="frontend_root")
async def frontend_root(request: Request):
    """Serve the SPA entry point for the root URL."""
    return await reverse_proxy(request, "index.html")


@frontend_router.get("/{path:path}", name="frontend_path")
async def frontend_path(path: str, request: Request):
    """Serve a built asset or fall back to the SPA for client-side routes."""
    return await reverse_proxy(request, path)


async def reverse_proxy(request: Request, path: str):
    """Resolve a Vite build path while supporting frontend history routing."""
    # API paths must never fall back to the SPA: an unknown endpoint is a 404,
    # not index.html.
    if request.url.path.startswith("/api_v1"):
        raise HTTPException(status_code=404)

    # Unknown frontend paths are client-side routes, so serve index.html; known
    # static assets and logos continue to use their built files.
    if (
        "assets" not in path
        and "logo_beets.png" not in path
        and "logo_flask.png" not in path
        and not path.startswith("favicon.ico")
    ):
        path = "index.html"

    for filename in ("assets", "logo_beets.png", "logo_flask.png"):
        if filename in path:
            path = path[path.index(filename) :]
            break

    root = Path(request.app.state.config["FRONTEND_DIST_DIR"])
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise HTTPException(status_code=404)
    response = FileResponse(target)
    response.headers["Cache-Control"] = "no-cache"
    return response
