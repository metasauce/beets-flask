"""Config endpoints for the frontend.

we need some of our settings in the frontend. proposed solution:
fetch settings once from the backend on first page-load.
"""

from pathlib import Path

from fastapi import APIRouter

from beets_flask.config import get_config

config_router = APIRouter(prefix="/config")


@config_router.get("/all")
def get_all():
    """Get nested dict representing the full (but redacted) beets config."""
    config = get_config()
    return config.beets_config.flatten(redact=True)


@config_router.get("/")
@config_router.get("")
def get_basic():
    """Get the config settings needed for the gui."""
    config = get_config()

    return {
        **config.to_dict(extra_fields=False),
        # the following ones are not part of the schema
        "beets_metadata_sources": config.beets_metadata_sources,
        "beets_version": config.beets_version,
    }


@config_router.get("/yaml/beets")
def get_raw_beets():
    """Get the raw beets config yaml file."""
    return _raw_config(get_config().get_beets_config_path())


@config_router.get("/yaml")
def get_raw():
    """Get the raw config yaml file for beets-flask."""
    return _raw_config(get_config().get_beets_flask_config_path())


@config_router.post("/refresh")
def refresh():
    """Refresh the config object.

    Mainly for debug purposes as it only refresh the config for
    the main thread.

    ```
    curl -X POST http://localhost:5001/api_v1/config/refresh
    ```
    """
    from beets_flask.config import get_config

    config = get_config()
    config.reload()
    return {"status": "ok"}


def _raw_config(path: Path) -> dict:
    return {"path": path, "content": Path(path).read_text()}
