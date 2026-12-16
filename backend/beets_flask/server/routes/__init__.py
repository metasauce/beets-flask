"""Compose the HTTP surface: a JSON API under /api_v1 and the built frontend."""

import re
from importlib.metadata import version
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from beets_flask.server.responses import JSONResponse

from .art_preview import art_router
from .beets import beets_router
from .config import config_router
from .db_models import register_state_models
from .exception import register_exception_handlers
from .file_upload import file_upload_router
from .frontend import frontend_router
from .inbox import inbox_router
from .library import library_router
from .monitor import monitor_router

_TITLE_PATTERNS = (
    (r"^(ResourceIdentifier|Relationship)\[Literal\[['\"](\w+)['\"]\]\]$", None),
    (
        r"^Document(?:WithIncluded)?\[list\[Resource\[(\w+)Attributes,",
        "{}ListDocument",
    ),
    (r"^Document(?:WithIncluded)?\[Resource\[(\w+)Attributes,", "{}Document"),
    (r"^Resource\[(\w+)Attributes,", "{}Resource"),
)


def _shorten_title(title: str) -> str:
    """Give generic Pydantic model titles a short display name."""
    for pattern, template in _TITLE_PATTERNS:
        if m := re.match(pattern, title):
            if template is None:
                return f"{m[2].title()}{m[1]}"
            return template.format(m[1])
    return title


def _finalize_schema(schema: dict[str, Any]) -> None:
    """Prune unused components and shorten generic schema names.

    OpenAPI has no parameterized ``$ref``s: Pydantic generates a flattened
    component key for every concrete generic model, and Swagger UI displays that
    key in response schemas. Renaming those components keeps the docs readable,
    while pruning drops schemas referenced only by routes outside the tagged API.
    """
    raw_schemas = schema.get("components", {}).get("schemas")
    if not isinstance(raw_schemas, dict):
        return
    schemas: dict[str, Any] = raw_schemas

    renamed: dict[str, str] = {}
    for old, component in list(schemas.items()):
        if not isinstance(component, dict):
            continue
        title = component.get("title")
        if not isinstance(title, str):
            continue
        short = _shorten_title(title)
        if short != title and short not in schemas and short not in renamed.values():
            component["title"] = short
            renamed[old] = short

    def ref_name(node: dict[str, Any]) -> str | None:
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            return ref.rsplit("/", 1)[-1]
        return None

    refs: set[str] = set()

    def collect(node: Any) -> None:
        if isinstance(node, dict):
            name = ref_name(node)
            if name is not None and name in schemas and name not in refs:
                refs.add(name)
                collect(schemas[name])
            for value in node.values():
                collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)

    collect(schema.get("paths", {}))
    kept: dict[str, Any] = {}
    for old, component in schemas.items():
        if old in refs:
            kept[renamed.get(old, old)] = component
    schema["components"]["schemas"] = kept

    def rewrite(node: Any) -> None:
        if isinstance(node, dict):
            name = ref_name(node)
            if name is not None and name in renamed:
                node["$ref"] = f"#/components/schemas/{renamed[name]}"
            for value in node.values():
                rewrite(value)
        elif isinstance(node, list):
            for value in node:
                rewrite(value)

    rewrite(schema)


class _ApiFastAPI(FastAPI):
    """FastAPI app that documents only routes using a declared OpenAPI tag."""

    def openapi(self) -> dict[str, Any]:
        if self.openapi_schema is None:
            schema = super().openapi()
            opted_in = {tag["name"] for tag in self.openapi_tags or []}
            schema["paths"] = {
                path: operations
                for path, operations in schema["paths"].items()
                if any(
                    opted_in.intersection(operation.get("tags", ()))
                    for operation in operations.values()
                    if isinstance(operation, dict)
                )
            }
            _finalize_schema(schema)
            self.openapi_schema = schema
        return self.openapi_schema


def register_routes(app: FastAPI) -> None:
    """Mount the API at ``/api_v1`` as a sub-app and serve the built frontend."""
    api = _ApiFastAPI(
        title="Beets-Flask API",
        description=(
            "Beets-Flask exposes its routes through this HTTP API so the music "
            "library and import workflows can be integrated into other tools and "
            "clients, not only the built-in web interface.\n\n"
            "Responses follow the JSON:API specification: resource objects "
            "with attributes and relationships are wrapped in documents with "
            "links, metadata, and optional included resources."
        ),
        version=version("beets-flask"),
        default_response_class=JSONResponse,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
        servers=[{"url": "/api_v1"}],
        openapi_tags=[
            {
                "name": "Artists",
                "description": "Browse artists aggregated from the beets library.",
            },
            {
                "name": "Albums",
                "description": (
                    "Browse, update, and delete albums in the beets library."
                ),
            },
            {
                "name": "Items",
                "description": (
                    "Browse, update, and delete items in the beets library."
                ),
            },
        ],
        max_body_size=app.state.config.MAX_CONTENT_LENGTH,
    )
    register_exception_handlers(api)

    for router in (
        art_router,
        beets_router,
        config_router,
        file_upload_router,
        inbox_router,
        library_router,
        monitor_router,
    ):
        api.include_router(router)

    register_state_models(api)
    app.mount("/api_v1", api)

    assets = Path(app.state.config["FRONTEND_DIST_DIR"]) / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    app.include_router(frontend_router)


__all__ = ["register_routes"]
