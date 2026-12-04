"""Shared JSON encoding for HTTP responses and Socket.IO payloads.

``json.dumps`` cannot serialize every value that reaches a handler, so both
transports use this encoder instead of Starlette's default.
"""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from starlette.responses import JSONResponse as StarletteJSONResponse


class JSONEncoder(json.JSONEncoder):
    """Serialize the types ``json.dumps`` handles with a TypeError by default."""

    def default(self, value: Any):
        if isinstance(value, bytes):
            return value.decode("utf-8")
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if is_dataclass(value) and not isinstance(value, type):
            return asdict(value)
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, Path):
            return str(value)
        return super().default(value)


class JSONResponse(StarletteJSONResponse):
    """Starlette response that serializes beets' non-standard JSON values."""

    def render(self, content: Any) -> bytes:
        return json.dumps(
            content,
            cls=JSONEncoder,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
