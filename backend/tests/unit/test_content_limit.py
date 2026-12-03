import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from beets_flask.server.content_limit import ContentSizeLimitMiddleware
from beets_flask.server.routes.exception import register_exception_handlers


@pytest.mark.parametrize("chunked", [False, True])
async def test_request_body_limit_rejects_oversized_content(chunked):
    app = FastAPI()

    @app.post("/")
    async def consume_body(request: Request):
        return {"size": len(await request.body())}

    register_exception_handlers(app)
    limited_app = ContentSizeLimitMiddleware(app, max_content_length=4)
    async with AsyncClient(
        transport=ASGITransport(app=limited_app, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as client:
        if chunked:

            async def body_chunks():
                yield b"123"
                yield b"456"

            response = await client.post("/", content=body_chunks())
        else:
            response = await client.post("/", content=b"12345")

    assert response.status_code == 413
    assert response.json()["type"] == "RequestEntityTooLarge"
