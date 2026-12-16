from sqlalchemy import select

from beets_flask.database.models import FolderInDb, SessionStateInDb, TaskStateInDb
from beets_flask.server.exceptions import NotFoundError

from .base import ModelAPIRouter
lazy from ..deps import DBSessionDep


class FolderAPIRouter(ModelAPIRouter[FolderInDb]):
    def __init__(self):
        super().__init__(
            model=FolderInDb,
            url_prefix="/dbfolder",
        )

    def _register_routes(self):
        super()._register_routes()
        # Register any additional routes specific to Folder here
        self.router.get("/by_task/{gui_id}")(self.get_by_taskid)

    def get_by_taskid(self, gui_id: str, session: DBSessionDep):
        """Get a folder by an import gui id.

        The import gui id is the same as a task id.
        """
        stmt = (
            select(FolderInDb)
            .join(SessionStateInDb, TaskStateInDb.session_id == SessionStateInDb.id)
            .join(TaskStateInDb, FolderInDb.id == SessionStateInDb.folder_hash)
            .where(
                TaskStateInDb.id == gui_id,
            )
        )
        folder = session.execute(stmt).scalars().first()

        if folder is None:
            raise NotFoundError("Folder not found")

        return folder.to_dict()
