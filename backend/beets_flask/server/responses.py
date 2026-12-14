"""JSON encoding for HTTP responses and Socket.IO payloads.

``json.dumps`` rejects the beets models, dataclasses and paths that reach the
handlers, so both transports encode with FastAPI's ``jsonable_encoder``.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi.encoders import jsonable_encoder
from starlette.responses import JSONResponse as StarletteJSONResponse


class JSONEncoder(json.JSONEncoder):
    """``json.dumps`` hook for values the default encoder cannot handle."""

    def default(self, value: Any):
        return jsonable_encoder(value)


class JSONResponse(StarletteJSONResponse):
    """Starlette response that serializes beets' non-standard JSON values."""

    def render(self, content: Any) -> bytes:
        return json.dumps(
            jsonable_encoder(content),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
