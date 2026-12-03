from __future__ import annotations

from typing import TYPE_CHECKING

from beets_flask.database.models.states import CandidateStateInDb, TaskStateInDb

from .base import ModelAPIRouter
from .folder import FolderAPIRouter
from .session import SessionAPIRouter

if TYPE_CHECKING:
    from fastapi import APIRouter


def register_state_models(app: APIRouter) -> None:
    """Register persisted importer-state endpoints under the API router.

    Session and folder routers retain their domain-specific handlers. Task and
    candidate use the generic CRUD router for the future API surface.
    """
    app.include_router(SessionAPIRouter().router)
    app.include_router(FolderAPIRouter().router)
    app.include_router(ModelAPIRouter(TaskStateInDb, url_prefix="/task").router)
    app.include_router(
        ModelAPIRouter(CandidateStateInDb, url_prefix="/candidate").router
    )
