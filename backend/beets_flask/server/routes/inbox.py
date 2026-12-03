from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

from cachetools import Cache
from fastapi import APIRouter
from sqlalchemy import func, select
from starlette.responses import PlainTextResponse

from beets_flask.database import db_session_factory
from beets_flask.database.models.states import FolderInDb, SessionStateInDb
from beets_flask.dir_size import dir_files, dir_size
from beets_flask.disk import (
    Archive,
    Folder,
    fs_item_from_path,
    path_to_folder,
)
from beets_flask.importer.progress import Progress
from beets_flask.logger import log
from beets_flask.server.context import request
from beets_flask.server.exceptions import InvalidUsageError, NotFoundError
from beets_flask.server.responses import JSONResponse
from beets_flask.server.utility import (
    pop_folder_params,
)
from beets_flask.server.websocket.status import (
    trigger_clear_cache,
)
from beets_flask.watchdog.inbox import (
    get_inbox_folders,
    get_inbox_for_path,
)

if TYPE_CHECKING:
    from datetime import datetime

inbox_router = APIRouter(prefix="/inbox")


@inbox_router.api_route("/tree", methods=["GET"])
async def get_tree():
    """Get all paths inside the inbox folder(s)."""

    inbox_folders = get_inbox_folders()

    # Create dict representation of inbox folders
    folders: list[Folder] = []
    for folder in inbox_folders:
        folders.append(path_to_folder(folder, subdirs=False))

    return JSONResponse(folders)


@inbox_router.api_route("/folder", methods=["POST"])
async def get_folder():
    """Get the folder structure for a given inbox folder.

    Parameters
    ----------
    folder_path : str
        The path to the folder to get the structure for.

    """
    params = await request.get_json()

    folder_hashes, folder_paths = pop_folder_params(params, allow_mismatch=True)

    if len(folder_paths) != 1 and len(folder_hashes) != 1:
        raise InvalidUsageError(
            "Only one folder path or hash must be provided. "
            f"Got: {folder_hashes=}, {folder_paths=}"
        )

    folder_path = folder_paths[0] if len(folder_paths) == 1 else None
    folder_hash = folder_hashes[0] if len(folder_hashes) == 1 else None

    # Only absolute paths are allowed
    if folder_path is not None and not Path(folder_path).is_absolute():
        raise InvalidUsageError(f"Only absolute paths are allowed. Got: {folder_path=}")

    folder: Folder | Archive | None = None

    # If a hash is provided, try to get the folder from the inbox cache first
    # If this fails, try to get from db
    if folder_hash is not None:
        inbox_folders = get_inbox_folders()
        for inbox_folder in inbox_folders:
            for f in path_to_folder(inbox_folder, subdirs=False).walk():
                if isinstance(f, (Folder, Archive)) and f.hash == folder_hash:
                    folder = f
                    break

            if folder is not None:
                break

        if folder is None:
            with db_session_factory() as session:
                stmt = select(FolderInDb).where(FolderInDb.id == folder_hash)
                f_in_db = session.execute(stmt).scalars().first()
                if f_in_db is not None:
                    folder = f_in_db.to_live_folder()

    # If a path is provided, and we did not find the folder via hash,
    # try to create folder or get it from db
    if folder is None and folder_path is not None:
        try:
            folder_path = Path(folder_path).resolve()
            # If the path is absolute, we can create the folder directly
            _folder = fs_item_from_path(folder_path, subdirs=False)
            assert isinstance(_folder, (Folder, Archive)), (
                "Path must be a folder or archive"
            )
            folder = _folder
        except FileNotFoundError:
            # Try to lookup in db, maybe folder doesn't exist anymore?
            with db_session_factory() as session:
                stmt = (
                    select(FolderInDb)
                    .where(FolderInDb.full_path == str(folder_path))
                    .order_by(FolderInDb.updated_at.desc())
                )

                f_in_db = session.execute(stmt).scalars().first()
                if f_in_db is not None:
                    folder = f_in_db.to_live_folder()

    # If we still don't have a folder, raise an error
    if folder is None:
        raise InvalidUsageError(
            f"Could not find folder with {folder_hash=} or path {folder_path=}.",
            status_code=404,
        )

    return JSONResponse(folder)


@inbox_router.api_route("/tree/refresh", methods=["POST"])
async def refresh_cache():
    """Clear the cache for the path_to_dict function."""
    await trigger_clear_cache()
    return PlainTextResponse("Ok")


@inbox_router.api_route("/delete", methods=["DELETE"])
async def delete():
    """Remove all folders provided in the request body via folder_paths.

    Parameters
    ----------
    folder_paths : list[str]
        The paths to the folders to remove.
    folder_hashes : list[str]
        The hashes of the folders to remove.

    """
    params = await request.get_json()
    folder_hashes, folder_paths = pop_folder_params(params, allow_empty=False)
    log.debug(f"Deleting folders: {folder_paths=}, {folder_hashes=}")

    # Deduplicate based on both path and hash (order-preserving)
    seen: set[tuple[Path, str]] = set()
    folder_paths_and_hashes = []
    for path, hash in zip(folder_paths, folder_hashes):
        if (path, hash) not in seen:
            seen.add((path, hash))
            folder_paths_and_hashes.append((path, hash))

    # Sort by length of the path (longest first, to delete the most nested
    # folders first)
    folder_paths_and_hashes = sorted(
        folder_paths_and_hashes, key=lambda x: len(x[0].parts), reverse=True
    )

    # Check that all hashes are (still) valid
    cache: Cache[str, bytes] = Cache(maxsize=2**16)
    folders: list[Folder | Archive] = []
    for folder_path, folder_hash in folder_paths_and_hashes:
        f = fs_item_from_path(folder_path, cache=cache)
        if not isinstance(f, (Folder, Archive)):
            log.debug(f"Skipping deletion of {folder_path}, not a folder or archive")
            continue
        folders.append(f)
        if f.hash != folder_hash:
            raise InvalidUsageError(
                "Folder hash does not match the current folder hash! "
                "Please refresh your hashes before deleting!",
            )

    # Delete the folders
    for f in folders:
        if isinstance(f, Archive):
            os.remove(f.full_path)
        elif isinstance(f, Folder):
            shutil.rmtree(f.full_path)
        else:
            raise InvalidUsageError(
                f"Cannot delete object of type {type(f)} at {f.full_path}"
            )

    # Clear the cache for the deleted folders
    await trigger_clear_cache()

    return JSONResponse(
        {
            "deleted": [f.full_path for f in folders],
            "hashes": [f.hash for f in folders],
        }
    )


# ------------------------------------------------------------------------------------ #
#                                         Stats                                        #
# ------------------------------------------------------------------------------------ #


class InboxStats(TypedDict):
    name: str
    path: str

    # Number of albums tagged via GUI
    tagged_via_gui: int
    # Number of albums imported via GUI
    imported_via_gui: int

    # Bytes of the inbox folder, None while the size walk runs or if it failed
    size: int | None
    nFiles: int

    last_created: datetime | None


@inbox_router.api_route("/stats", methods=["GET"])
async def stats_for_all():
    """Get the stats for all inbox folders.

    Parameters
    ----------
    folder : str (optional)
        The folder to compute stats for. If not provided, all inbox folders are used.

    """
    folders = get_inbox_folders()
    stats = await asyncio.gather(*(compute_stats(f) for f in folders))
    return JSONResponse(stats)


async def compute_stats(folder: str):
    """Compute the stats for the inbox folder.

    # Path parameters
    folder: str (optional) - The folder to compute stats for

    """
    inbox = get_inbox_for_path(folder)
    if inbox is None:
        raise NotFoundError(f"Inbox folder `{folder} not found.")

    p = Path(folder)

    # Compute session stats
    with db_session_factory() as session:
        stmt = (
            select(func.count())
            .select_from(SessionStateInDb)
            .join(FolderInDb)
            .where(FolderInDb.full_path.like(f"{folder}%"))
            .where(SessionStateInDb.progress >= Progress.PREVIEW_COMPLETED)
        )
        n_tagged = session.execute(stmt).scalar_one()

        stmt = (
            select(func.count())
            .select_from(SessionStateInDb)
            .join(FolderInDb)
            .where(FolderInDb.full_path.like(f"{folder}%"))
            .where(SessionStateInDb.progress == Progress.IMPORT_COMPLETED)
        )
        n_imported = session.execute(stmt).scalar_one()

        # last created session
        stmt = (
            select(SessionStateInDb.created_at)
            .join(FolderInDb)
            .where(FolderInDb.full_path.like(f"{folder}%"))
            .order_by(SessionStateInDb.created_at.desc())
            .limit(1)
        )
        last_created = session.execute(stmt).scalars().first()

    # A response waits at most two seconds for the du walk. The walk keeps
    # running, so the next request can return the size.
    try:
        async with asyncio.timeout(2):
            size = await dir_size(p)
    except TimeoutError:
        size = None

    ret_map: InboxStats = {
        "name": inbox.name,
        "path": inbox.path,
        "nFiles": dir_files(p),
        "size": size,
        "tagged_via_gui": n_tagged,
        "imported_via_gui": n_imported,
        "last_created": last_created,
    }

    return ret_map
