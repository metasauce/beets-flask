from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from beets_flask.config import get_server_config
from beets_flask.logger import log

from .models import Base

engine: Engine | None = None
session_factory: sessionmaker[Session]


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
    global engine, session_factory

    engine = create_engine(
        get_server_config()["DATABASE_URI"],
        # The following arguments help save some RAM by reducing idle connections
        poolclass=QueuePool,
        pool_size=5,  # Max active connections (was unlimited)
        max_overflow=10,  # Queue overflow
        pool_recycle=3600,  # Recycle stale connections
        pool_pre_ping=True,  # Validate before use
    )
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def db_session_factory(session: Session | None = None):
    """Session as a context, committed on success and always closed.

    Passing an existing session nests without closing it, so an outer block can
    wrap several inner ones.
    """
    is_outermost = session is None
    if is_outermost:
        try:
            session = session_factory()
        except NameError:
            _setup_factory()
            session = session_factory()

    try:
        yield session
        session.commit()  # type: ignore[union-attr]
    except Exception:
        session.rollback()  # type: ignore[union-attr]
        raise
    finally:
        if is_outermost:
            session.close()  # type: ignore[union-attr]


def _reset_database():
    Base.metadata.drop_all(bind=engine)  # type: ignore
    Base.metadata.create_all(bind=engine)  # type: ignore
