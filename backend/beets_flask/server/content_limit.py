"""Enforce the request-size limit Quart applied from ``MAX_CONTENT_LENGTH``.

FastAPI/Starlette does not apply the config value to request bodies automatically.
This wrapper checks a declared length early and also counts streamed chunks, so
chunked uploads cannot bypass the 2 GiB default without buffering files in memory.
"""

from __future__ import annotations

from starlette.exceptions import HTTPException

from .responses import JSONResponse


class ContentSizeLimitMiddleware:
    """Reject HTTP request bodies larger than the configured byte limit."""

    def __init__(self, app, max_content_length: int):
        self.app = app
        self.max_content_length = max_content_length

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Reject known oversize requests before invoking route code; streaming
        # requests are checked incrementally in ``limited_receive`` below.
        content_length = dict(scope["headers"]).get(b"content-length")
        if content_length is not None and int(content_length) > self.max_content_length:
            await self._send_too_large(scope, receive, send)
            return

        received = 0

        async def limited_receive():
            """Count ASGI body chunks while leaving streaming semantics intact."""
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_content_length:
                    raise HTTPException(
                        status_code=413,
                        detail="Request body exceeds the configured maximum size.",
                    )
            return message

        await self.app(scope, limited_receive, send)

    async def _send_too_large(self, scope, receive, send):
        response = JSONResponse(
            {
                "type": "RequestEntityTooLarge",
                "message": "413 Request Entity Too Large: Request body exceeds the "
                "configured maximum size.",
                "description": "Request body exceeds the configured maximum size.",
            },
            status_code=413,
        )
        await response(scope, receive, send)
