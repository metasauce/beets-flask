from datetime import datetime
from typing import TYPE_CHECKING, TypeVar

from fastapi import APIRouter, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from beets_flask.database.models.base import Base
from beets_flask.server.exceptions import InvalidUsageError
from beets_flask.server.routes.deps import DBSessionDep

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["ModelAPIRouter"]

T = TypeVar("T", bound=Base)


class ModelAPIRouter[T: Base]:
    """Generic CRUD router for a database model."""

    router: APIRouter
    model: type[T]

    def __init__(self, model: type[T], url_prefix: str | None = None):
        # Use the model name as the default URL prefix
        if url_prefix is None:
            url_prefix = model.__name__.lower()

        self.model = model
        self.router = APIRouter(prefix=url_prefix)

        self._register_routes()

    def _register_routes(self) -> None:
        """Register the routes for this router."""
        self.router.get("/")(self.get_all)
        self.router.get("")(self.get_all)
        self.router.get("/id/{id}")(self.get_by_id)
        self.router.delete("/id/{id}")(self.delete_by_id)

    def get_all(
        self,
        request: Request,
        session: DBSessionDep,
        cursor: str | None = None,
        n_items: int = 50,
    ):
        items, next_cursor = _get_n_with_cursor(
            self.model, session, _cursor_from_string(cursor), n_items
        )

        cursor_str = _cursor_to_string(next_cursor)
        next_url = (
            f"{request.url.path}?cursor={cursor_str}&n_items={n_items}"
            if cursor_str is not None
            else None
        )
        return {"items": items, "next": next_url}

    def get_by_id(self, id: str, session: DBSessionDep):
        item = self.model.get_by(self.model.id == id, session=session)
        if not item:
            raise InvalidUsageError(
                f"Item with id {id} not found",
                status_code=status.HTTP_404_NOT_FOUND,
            )

        return item.to_dict()

    def delete_by_id(self, id: str, session: DBSessionDep):
        item = self.model.get_by(self.model.id == id, session=session)
        if not item:
            return {"message": f"Item with id {id} not found"}
        session.delete(item)

        return {"message": f"Item with id {id} deleted successfully"}


# ------------------------------- Local Utility ------------------------------ #


def _cursor_to_string(cursor: tuple[datetime, str] | None) -> str | None:
    if cursor is None:
        return None
    return f"{cursor[0].isoformat()},{cursor[1]}".encode().hex()


def _cursor_from_string(cursor: str | None) -> tuple[datetime, str] | None:
    """Decode a cursor encoded as hex of ``"datetime,id"``."""
    if cursor is None:
        return None
    try:
        created_at, item_id = bytes.fromhex(cursor).decode("utf-8").split(",")
        return datetime.fromisoformat(created_at), item_id
    except ValueError as exc:
        raise InvalidUsageError("Invalid parameter'cursor'") from exc


def _get_n_with_cursor[T: Base](
    model: type[T],
    session: Session,
    cursor: tuple[datetime, str] | None = None,
    n_items: int = 50,
):
    """Seek pagination for all items in the database."""
    query = select(model)
    if cursor:
        query = query.where(
            # cursor is a combination of date and model id, this is faster than
            # just using an offset
            (model.created_at <= cursor[0]).__and__(model.id < cursor[1])
        )
    query = query.order_by(model.created_at.desc(), model.id.desc()).limit(n_items)
    items: Sequence[T] = session.execute(query).scalars().all()

    # Determine the next cursor
    if len(items) == n_items:
        last_item = items[-1]
        next_cursor = (last_item.created_at, last_item.id)
    else:
        next_cursor = None

    return [item.to_dict() for item in items], next_cursor
