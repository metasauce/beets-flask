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

    data = await response.get_json()

    assert "gui" in data
    assert "import" in data
    assert "match" in data


@pytest.mark.asyncio
async def test_basic_config_accepts_both_trailing_slash_forms(client):
    with_slash = await client.get("/api_v1/config/")
    without_slash = await client.get("/api_v1/config")

    assert with_slash.status_code == without_slash.status_code == 200
    assert with_slash.json() == without_slash.json()


@pytest.mark.asyncio
async def test_get_route_supports_head_and_options(client):
    head_response = await client.head("/api_v1/config/all")
    options_response = await client.options("/api_v1/config/all")

    assert head_response.status_code == 200
    assert head_response.content == b""
    assert options_response.status_code == 200
    assert options_response.headers["allow"] == "GET, HEAD, OPTIONS"
