"""Routes exposing the beets library."""

from fastapi import APIRouter

from .artwork import artwork_router
from .audio import audio_router
from .metadata import metadata_router
from .stats import stats_router

library_router = APIRouter(prefix="/library")
for router in (
    artwork_router,
    audio_router,
    stats_router,
    metadata_router,
):
    library_router.include_router(router)
