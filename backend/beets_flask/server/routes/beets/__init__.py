"""JSON:API routes exposing the beets library under ``/api_v1/beets``."""

from fastapi import APIRouter

from .albums import albums_router
from .artists import artists_router
from .items import items_router

beets_router = APIRouter(prefix="/beets")
for router in (
    items_router,
    albums_router,
    artists_router,
):
    beets_router.include_router(router)

__all__ = ["beets_router"]
