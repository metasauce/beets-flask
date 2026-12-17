"""Optional indexes on the beets library that the library views rely on.

beets only indexes the album id and the flexible attribute tables. Paging
items ordered by `added` and aggregating artists then need a full scan of the
`items` table, which takes seconds for large libraries since its rows are wide
(lyrics, comments, ...), as do the item counts of the library stats. These
indexes make them independent of the library size.

beets-flask does not modify the beets library by default, so the indexes are
opt-in (`gui.library.create_indexes`). All of them carry the prefix
`beets_flask_`, and disabling the option drops them again.

Creating them on a large library takes a few seconds once, so this runs at
container startup and not within a request.
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from beets_flask.logger import log

if TYPE_CHECKING:
    from beets.library import Library

LIBRARY_INDEXES: dict[str, str] = {
    # /library/items is ordered by `added, id`; mtime and length make it a
    # covering index for the item counts of /library/stats
    "beets_flask_items_added": "items (added, id, mtime, length)",
    # /library/artists reads only these two columns of every item
    "beets_flask_items_artist_added": "items (artist, added)",
}


def ensure_library_indexes(lib: Library | None = None) -> None:
    """Create the indexes if enabled, drop them if disabled.

    Does nothing if the library is configured as read-only, and only logs
    if the database cannot be written.
    """
    from beets.ui import _open_library

    from beets_flask.config import get_config

    config = get_config()
    if config.data.gui.library.readonly:
        log.debug("Library is read-only, not changing library indexes")
        return

    if lib is None:
        lib = _open_library(config.beets_config)

    if config.data.gui.library.create_indexes:
        statements = [
            f"CREATE INDEX IF NOT EXISTS {name} ON {columns}"
            for name, columns in LIBRARY_INDEXES.items()
        ]
    else:
        # Only write to the library if an earlier run created indexes
        statements = [f"DROP INDEX {name}" for name in _existing_indexes(lib)]

    if not statements:
        return

    try:
        with lib.transaction() as tx:
            for statement in statements:
                tx.mutate(statement)
    except sqlite3.OperationalError as e:
        log.warning(f"Could not change library indexes: {e}")


def _existing_indexes(lib: Library) -> list[str]:
    with lib.transaction() as tx:
        rows = tx.query("SELECT name FROM sqlite_master WHERE type = 'index'")
    return [row[0] for row in rows if row[0] in LIBRARY_INDEXES]
