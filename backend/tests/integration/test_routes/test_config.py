import pytest


@pytest.mark.asyncio
async def test_get_all(client):
    # Not really much we can test here
    response = await client.get("/api_v1/config/all")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_get_basic(client):
    response = await client.get("/api_v1/config/")

    assert response.status_code == 200

    data = response.json()

    assert "gui" in data
    assert "import" in data
    assert "match" in data


@pytest.mark.asyncio
async def test_config_accepts_both_trailing_slash_forms(client):
    with_slash = await client.get("/api_v1/config/")
    without_slash = await client.get("/api_v1/config")

    assert with_slash.status_code == without_slash.status_code == 200
    assert with_slash.json() == without_slash.json()


@pytest.mark.asyncio
async def test_head_is_not_registered(client):
    # FastAPI's APIRoute does not add HEAD for GET routes, and no middleware
    # emulates it any more. Clients that need HEAD must advertise it.
    head_response = await client.head("/api_v1/config/all")

    assert head_response.status_code == 405


@pytest.mark.asyncio
async def test_options_is_unhandled_without_cors(client):
    # No CORS middleware is configured: the frontend is served from the same
    # origin, so browsers never send a preflight OPTIONS request.
    response = await client.options("/api_v1/config/all")

    assert response.status_code == 405
