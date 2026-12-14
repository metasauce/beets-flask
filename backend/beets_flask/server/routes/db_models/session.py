from datetime import datetime, timedelta
from typing import TypedDict
lazy from pathlib import Path

from fastapi import Query, status
from pydantic import BaseModel, ConfigDict, Field
from rq.job import Job
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from beets_flask import invoker
from beets_flask.database.mapper.base import Context
from beets_flask.database.mapper.states import SessionStateMapper
from beets_flask.database.models.match import (
    AlbumInfo,
    AlbumMatch,
    Distance,
    Match,
    TrackInfo,
    TrackMatch,
)
from beets_flask.database.models.states import (
    CandidateStateInDb,
    FolderInDb,
    SessionStateInDb,
    TaskStateInDb,
)
from beets_flask.importer.progress import FolderStatus, Progress
from beets_flask.invoker.job import ExtraJobMeta
from beets_flask.logger import log
from beets_flask.server.exceptions import (
    InvalidUsageError,
    NotFoundError,
    SerializedException,
)
from beets_flask.server.websocket.status import FolderStatusUpdate, JobStatusUpdate
lazy from beets_flask.server.routes.deps import DBSessionDep

from .base import ModelAPIRouter

__all__ = ["MinimalSession", "SessionAPIRouter"]


class MinimalBestCandidateInfo(TypedDict):
    """Minimal best-match info for chips and session summaries."""

    data_source: str
    distance: float
    duplicates: list[int]


class MinimalSession(TypedDict):
    """Minimal session info for chips and session summaries."""

    session_id: str
    # The folder hash for when the session was run. May differ from the
    # current (live) folder hash if the content changed since then.
    folder_hash: str

    # Minimal info for the best candidate
    best_candidate: MinimalBestCandidateInfo


class EnqueueRequest(BaseModel):
    """Body of the enqueue endpoint: folder selection plus job options."""

    model_config = ConfigDict(extra="allow")

    kind: str | None = None
    folder_hashes: list[str] = Field(default_factory=list)
    folder_paths: list[Path] = Field(default_factory=list)
    job_frontend_refs: list[str] | None = None


class AddCandidatesRequest(BaseModel):
    """Body of the add_candidates endpoint."""

    model_config = ConfigDict(extra="allow")

    task_id: str | None = None
    session_id: str | None = None
    job_frontend_refs: list[str] | None = None


def _extra_meta(job_refs: list[str] | None, n_jobs: int) -> list[ExtraJobMeta]:
    """One entry of job metadata per job."""
    if job_refs is None:
        return [ExtraJobMeta() for _ in range(n_jobs)]
    if len(job_refs) != n_jobs:
        raise InvalidUsageError(f"job_frontend_refs must be a list of length {n_jobs}")
    return [ExtraJobMeta(job_frontend_ref=ref) for ref in job_refs]


class SessionAPIRouter(ModelAPIRouter[SessionStateInDb]):
    def __init__(self):
        super().__init__(SessionStateInDb, url_prefix="/session")

    def _register_routes(self) -> None:
        """Register the routes for the session router."""
        super()._register_routes()
        self.router.get("/full")(self.get_full)
        self.router.get("/status")(self.get_status)
        self.router.get("/minimal")(self.get_minimal)

        self.router.post("/enqueue")(self.enqueue)
        self.router.post("/add_candidates")(self.add_candidates)

    def get_full(
        self,
        session: DBSessionDep,
        folder_hash: str | None = None,
        folder_path: str | None = None,
    ):
        """Return the latest session state for a folder hash or fallback path."""

        if not folder_hash and not folder_path:
            raise InvalidUsageError(
                "Provide one folder hash OR one folder path",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        item = self.model.get_by_hash_and_path(
            hash=folder_hash,
            path=folder_path,
            db_session=session,
        )

        if not item:
            # TODO: by path, validation of session hash
            # raise, but we do not want to spam the
            # frontend console with errors.
            # we manually handle this in sessionQueryOptions.
            raise NotFoundError(
                f"Item with {folder_hash=} {folder_path=} not found",
                status_code=status.HTTP_200_OK,
            )

        mapper = SessionStateMapper(want_to_serialize=True)
        live_state = mapper.from_db(item, Context())
        return live_state.serialize()

    def get_minimal(
        self,
        session: DBSessionDep,
        folder_hashes: list[str] = Query(default=[], alias="folder_hash"),
        folder_paths: list[str] = Query(default=[], alias="folder_path"),
    ):
        """Return minimal best-match chip info keyed by live folder hash."""
        if len(folder_hashes) == 0:
            raise InvalidUsageError(
                "Provide at least one folder hash",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        if len(folder_hashes) != len(folder_paths):
            raise InvalidUsageError(
                "Provide the same number of folder hashes and paths",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        data: dict[str, MinimalSession] = {}
        session_ids = self.model.get_ids_by_hash_and_path(
            list(zip(folder_hashes, folder_paths)),
            session,
        )
        resolved_ids = [sid for sid in session_ids if sid is not None]
        if resolved_ids:
            # Rank candidates within each session by their normalized
            # distance (CandidateStateInDb.normalized_distance) so only the
            # best candidate per session is loaded. Select just the scalar
            # fields we need - no ORM entities, so no tasks or matches are
            # loaded.
            #
            # AlbumMatch/TrackMatch are joined-table subclasses of Match:
            # aliased(..., flat=True) prevents SQLAlchemy from
            # auto-generating overlapping-table aliases.
            album_match = aliased(AlbumMatch, flat=True)
            track_match = aliased(TrackMatch, flat=True)

            # build the CTE/subquery for ranking
            best_candidate = (
                select(
                    SessionStateInDb.folder_hash,
                    SessionStateInDb.id.label("session_id"),
                    CandidateStateInDb.duplicate_ids,
                    CandidateStateInDb.normalized_distance.label("distance"),
                    func.coalesce(
                        AlbumInfo.data["data_source"].as_string(),
                        TrackInfo.data["data_source"].as_string(),
                    ).label("data_source"),
                    func.row_number()
                    .over(
                        partition_by=SessionStateInDb.id,
                        order_by=CandidateStateInDb.normalized_distance,
                    )
                    .label("rn"),
                )
                .select_from(CandidateStateInDb)
                .join(
                    TaskStateInDb,
                    TaskStateInDb.id == CandidateStateInDb.task_id,
                )
                .join(
                    SessionStateInDb,
                    SessionStateInDb.id == TaskStateInDb.session_id,
                )
                .join(Match, Match.id == CandidateStateInDb.match_id)
                .join(Distance, Distance.id == Match.distance_id)
                # we need outer joins because of the polymorphism of match
                .outerjoin(album_match, album_match.id == Match.id)
                .outerjoin(AlbumInfo, AlbumInfo.id == album_match.info_id)
                .outerjoin(track_match, track_match.id == Match.id)
                .outerjoin(TrackInfo, TrackInfo.id == track_match.info_id)
                .where(SessionStateInDb.id.in_(resolved_ids))
                .subquery()
            )

            stmt = select(
                best_candidate.c.session_id,
                best_candidate.c.folder_hash,
                best_candidate.c.duplicate_ids,
                best_candidate.c.distance,
                best_candidate.c.data_source,
            ).where(best_candidate.c.rn == 1)
            rows = session.execute(stmt).all()

            rows_by_session = {row[0]: row[1:] for row in rows}
            for session_id, folder_hash_org in zip(session_ids, folder_hashes):
                if session_id is None or not (row := rows_by_session.get(session_id)):
                    continue
                folder_hash_sess, duplicate_ids, distance, data_source = row
                dup_ids = (
                    [int(dup_id) for dup_id in duplicate_ids.split(";")]
                    if duplicate_ids
                    else []
                )
                data[folder_hash_org] = MinimalSession(
                    session_id=session_id,
                    folder_hash=folder_hash_sess,
                    best_candidate=MinimalBestCandidateInfo(
                        duplicates=dup_ids,
                        distance=distance,
                        data_source=data_source,
                    ),
                )

        return data

    async def enqueue(self, request: EnqueueRequest):
        """Start a new session or enqueue a job for existing folders."""
        kind = request.kind
        if kind is None:
            raise InvalidUsageError(
                "kind must be one of " + str(invoker.EnqueueKind.__members__)
            )
        if len(request.folder_hashes) != len(request.folder_paths):
            raise InvalidUsageError(
                "folder_hashes and folder_paths must be of the same length"
            )

        extra_meta = _extra_meta(request.job_frontend_refs, len(request.folder_hashes))
        params = request.model_dump(
            exclude={"kind", "folder_hashes", "folder_paths", "job_frontend_refs"}
        )
        jobs: list[Job] = []

        for hash, path, meta in zip(
            request.folder_hashes, request.folder_paths, extra_meta
        ):
            jobs.append(
                await invoker.enqueue(
                    hash,
                    str(path),
                    invoker.EnqueueKind.from_str(kind),
                    extra_meta=meta,
                    **params,
                )
            )

        return JobStatusUpdate(
            message=f"{len(jobs)} added as kind: {kind}",
            num_jobs=len(jobs),
            job_metas=[j.get_meta() for j in jobs],  # type: ignore
        )

    async def add_candidates(
        self, session: DBSessionDep, request: AddCandidatesRequest
    ):
        """Search for new candidates for one task or session."""
        folder_hash: str | None = None
        folder_path: str | None = None
        if request.session_id is not None:
            session_indb = session.get(SessionStateInDb, request.session_id)
            if session_indb is None:
                raise InvalidUsageError(
                    f"Session with session_id {request.session_id} not found",
                )
            folder_path = session_indb.folder.full_path
            folder_hash = session_indb.folder.hash

        if request.task_id is not None:
            task_indb = session.get(TaskStateInDb, request.task_id)
            if task_indb is None:
                raise InvalidUsageError(
                    f"Task with task_id {request.task_id} not found",
                )
            folder_path = task_indb.session.folder.full_path
            folder_hash = task_indb.session.folder.hash

        if folder_hash is None or folder_path is None:
            raise InvalidUsageError(
                "task_id or session_id must be provided",
            )

        params = request.model_dump(
            exclude={"task_id", "session_id", "job_frontend_refs"}
        )
        job = await invoker.enqueue(
            folder_hash,
            folder_path,
            invoker.EnqueueKind.PREVIEW_ADD_CANDIDATES,
            extra_meta=_extra_meta(request.job_frontend_refs, 1)[0],
            **params,
        )

        return JobStatusUpdate(
            message=f"searching_candidates for {folder_path} folders",
            num_jobs=1,
            job_metas=[job.get_meta()],  # type: ignore
        )

    def get_status(
        self,
        session: DBSessionDep,
        folder_hashes: list[str] = Query(default=[], alias="folder_hash"),
        folder_paths: list[str] = Query(default=[], alias="folder_path"),
    ):
        """Get import status for the given folders, or all folders without params."""

        if len(folder_hashes) != len(folder_paths):
            raise InvalidUsageError(
                "Provide the same number of folder hashes and paths",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        stats: list[FolderStatusUpdate] = []

        if len(folder_hashes) == 0:
            stmt = select(FolderInDb).order_by(FolderInDb.created_at.desc())
            folders = session.execute(stmt).scalars().all()
            folder_hashes = [f.hash for f in folders]
            folder_paths = [f.full_path for f in folders]

        log.debug(f"Checking status for {len(folder_hashes)} folders")

        # Load the jobs once per request, not once per folder: each load reads
        # every job of every registry from redis.
        jobs_by_kind = _get_jobs_by_kind()

        for hash, path in zip(folder_hashes, folder_paths):
            log.debug(f"Checking folder status via session from db: {path} ({hash})")
            db_status, db_date, db_exc = _get_folder_status_from_db(hash, session)
            log.debug(f"Found {db_status=} {db_date=} {db_exc=}")

            log.debug(f"Checking folder status via job queues: {path} ({hash})")
            job_status, job_date, job_exc = _get_folder_status_from_queues(
                hash, jobs_by_kind
            )
            log.debug(f"Found {job_status=} {job_date=} {job_exc=}")

            # just for None casting, timezones prevent comparing
            if db_date is not None:
                db_date = db_date.replace(tzinfo=None)
            if job_date is not None:
                job_date = job_date.replace(tzinfo=None)

            folder_status = FolderStatus.UNKNOWN
            exc = None
            if db_date is None and job_date is None:
                pass
            elif (db_date or datetime.min) + timedelta(seconds=1) >= (
                job_date or datetime.min
            ):
                # Sometimes, the job_date might be some .7secs after db_date and would
                # get favoured, so we added a second of leeway.
                log.debug(f"Using status from DB: {db_date} >= {job_date}")
                folder_status = db_status
                exc = db_exc
            else:
                log.debug(f"Using status from job queue : {db_date} < {job_date}")
                folder_status = job_status
                exc = job_exc

            stats.append(
                FolderStatusUpdate(
                    path=str(path), hash=hash, status=folder_status, exc=exc
                )
            )

        return stats


_PROGRESS_STATUS = {
    Progress.NOT_STARTED: FolderStatus.NOT_STARTED,
    Progress.DELETING: FolderStatus.DELETING,
    Progress.DELETION_COMPLETED: FolderStatus.DELETED,
    Progress.PREVIEW_COMPLETED: FolderStatus.PREVIEWED,
    Progress.IMPORT_COMPLETED: FolderStatus.IMPORTED,
}
_JOB_STATUS = {
    ("started", "import"): FolderStatus.IMPORTING,
    ("started", "preview"): FolderStatus.PREVIEWING,
    ("finished", "import"): FolderStatus.IMPORTED,
    ("finished", "preview"): FolderStatus.PREVIEWED,
}


def _get_folder_status_from_db(
    hash: str,
    session: Session,
) -> tuple[FolderStatus, datetime | None, SerializedException | None]:
    stmt_s = (
        select(SessionStateInDb)
        .where(SessionStateInDb.folder_hash == hash)
        .order_by(SessionStateInDb.folder_revision.desc())
    )
    s_state_indb = session.execute(stmt_s).scalars().first()
    if s_state_indb is None:
        return FolderStatus.UNKNOWN, None, None

    progress = s_state_indb.progress
    status = _PROGRESS_STATUS.get(progress)
    if status is None:
        if progress < Progress.PREVIEW_COMPLETED:
            status = FolderStatus.PREVIEWING
        elif progress < Progress.IMPORT_COMPLETED:
            status = FolderStatus.IMPORTING
        else:
            status = FolderStatus.UNKNOWN

    if s_state_indb.exception is not None:
        return FolderStatus.FAILED, s_state_indb.updated_at, s_state_indb.exception
    return status, s_state_indb.updated_at, None


def _get_jobs_by_kind() -> dict[str, list[Job]]:
    """Load all jobs from the redis queues, sorted by the queue/job status."""
    from beets_flask.redis import queues, redis_conn

    registries = (
        ("queued", None),
        ("scheduled", "scheduled_job_registry"),
        ("started", "started_job_registry"),
        ("failed", "failed_job_registry"),
        ("finished", "finished_job_registry"),
    )
    q_kinds: dict[str, list[Job]] = {}
    for kind, attr in registries:
        q_kinds[kind] = []
        for q in queues:
            registry = q if attr is None else getattr(q, attr)
            q_kinds[kind].extend(_get_jobs(registry, connection=redis_conn))

    return q_kinds


def _get_folder_status_from_queues(
    hash: str,
    q_kinds: dict[str, list[Job]] | None = None,
) -> tuple[FolderStatus, datetime | None, SerializedException | None]:
    if q_kinds is None:
        q_kinds = _get_jobs_by_kind()

    # We always want the latest info, no matter from which queue.
    job_date = None
    status = FolderStatus.UNKNOWN
    exc = None

    for kind, jobs in q_kinds.items():
        meta_job_date = _is_hash_in_jobs(hash, jobs)
        if meta_job_date is None:
            continue

        meta, job, _job_date = meta_job_date
        if job_date is not None and _job_date <= job_date:
            continue
        job_date = _job_date

        if kind in {"queued", "scheduled"}:
            status = FolderStatus.PENDING
        elif kind == "failed":
            status = FolderStatus.FAILED
        elif kind in {"started", "finished"}:
            job_kind = meta.get("job_kind", "")
            job_type = (
                "import"
                if "import" in job_kind
                else "preview"
                if "preview" in job_kind
                else None
            )
            if job_type is None:
                raise ValueError("Unknown job kind")
            status = _JOB_STATUS[(kind, job_type)]
        else:
            status = FolderStatus.UNKNOWN

        result = job.latest_result()
        value = result.return_value if result is not None else None
        if isinstance(value, dict) and {"type", "message"} <= value.keys():
            exc = SerializedException(
                type=value["type"],
                message=value["message"],
                description=value.get("description"),
                trace=value.get("trace"),
            )
            status = FolderStatus.FAILED
        else:
            exc = None

    return status, job_date, exc


def _get_jobs(registry, connection):
    return [
        j
        for j in Job.fetch_many(registry.get_job_ids(), connection=connection)
        if j is not None
    ]


def _is_hash_in_jobs(
    hash: str, jobs: list[Job]
) -> tuple[dict[str, str], Job, datetime] | None:
    for j in jobs:
        meta = j.get_meta(False)
        if meta.get("folder_hash") != hash:
            continue
        # Jobs do not have an updated_at attribute.
        dates = [
            d for d in (j.enqueued_at, j.started_at, j.created_at, j.ended_at) if d
        ]
        return meta, j, max(dates)
    return None
