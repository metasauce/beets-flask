from __future__ import annotations

import threading
from contextlib import contextmanager
from contextvars import ContextVar, Token

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.pool import QueuePool, StaticPool

from beets_flask.config import get_server_config
from beets_flask.logger import log

from .models import Base

engine: Engine | None = None
session_factory: scoped_session[Session]

# Request scope for the scoped session. Threads are not a usable scope: FastAPI
# runs sync handlers in a threadpool, so the thread that opens a session is not
# the thread that has to discard it.
_session_scope: ContextVar[object | None] = ContextVar("db_session_scope", default=None)


def _scope_key() -> object:
    """Group sessions by request; fall back to the thread outside one."""
    scope = _session_scope.get()
    return scope if scope is not None else threading.get_ident()


def new_session_scope() -> Token[object | None]:
    """Start a fresh session scope for the current request."""
    return _session_scope.set(object())


def reset_session_scope(token: Token[object | None]) -> None:
    """Leave the scope created by :func:`new_session_scope`."""
    _session_scope.reset(token)


def setup_database() -> None:
    """Initialize the engine and session factory from server config.

    Idempotent: the engine belongs to the process, so repeated calls keep the
    existing one. Applies the optional startup reset.
    """
    if engine is not None:
        return
    _setup_factory()
    if get_server_config()["RESET_DB_ON_START"]:
        log.warning("Resetting database due to RESET_DB=True in config")
        _reset_database()


def dispose_database() -> None:
    """Close pooled connections held by the engine."""
    if engine is not None:
        engine.dispose()


def _setup_factory():
    """Create the shared SQLAlchemy engine and session factory."""
    global engine
    global session_factory

    uri = get_server_config()["DATABASE_URI"]
    if ":memory:" in uri or uri.rstrip("/") == "sqlite:":
        # A shared in-memory database only exists while its single connection
        # lives, and every session has to see the same schema.
        engine = create_engine(
            uri, poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
    else:
        engine = create_engine(
            uri,
            # The following arguments help save some RAM by reducing idle connections
            poolclass=QueuePool,
            pool_size=5,  # Max active connections (was unlimited)
            max_overflow=10,  # Queue overflow
            pool_recycle=3600,  # Recycle stale connections
            pool_pre_ping=True,  # Validate before use
        )
    session_factory = scoped_session(
        sessionmaker(bind=engine, expire_on_commit=False), scopefunc=_scope_key
    )


@contextmanager
def db_session_factory(session: Session | None = None):
    """Databases session as context.

    Makes sure sessions are closed at the end.
    If an existing session is provided, it will not be closed at the end.
    This allows to wrap multiple `with db_session()` blocks around each
    other without closing the outer session.

    Example:
    ```
    with db_session() as session:
        tag.foo = "bar"
        session.merge(tag)
        return tag.to_dict()

    existingSession = session_factory()
    with db_session(session) as s:
        tag.foo = "bar"
        s.merge(tag)
        return tag.to_dict()
    ```

    """
    is_outermost = session is None
    if is_outermost:
        try:
            session = session_factory()
        except NameError:
            _setup_factory()
            session = session_factory()

    try:
        # mypy does not resolve our try/catch for None-Type check. ignore type errors.``
        yield session
        session.commit()  # type: ignore
    except:
        session.rollback()  # type: ignore
        raise
    finally:
        if is_outermost:
            session.close()  # type: ignore


def _reset_database():
    Base.metadata.drop_all(bind=engine)  # type: ignore
    Base.metadata.create_all(bind=engine)  # type: ignore
