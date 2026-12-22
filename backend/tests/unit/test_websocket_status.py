from unittest.mock import AsyncMock

import pytest

from beets_flask.server.websocket.status import FileSystemUpdate, send_status_update


async def test_send_status_update_disconnects_on_error(monkeypatch):
    client = AsyncMock()
    client.call.side_effect = TimeoutError
    created_kwargs = {}

    def make_client(**kwargs):
        created_kwargs.update(kwargs)
        return client

    monkeypatch.setattr(
        "beets_flask.server.websocket.status.socketio.AsyncClient", make_client
    )
    with pytest.raises(TimeoutError):
        await send_status_update(FileSystemUpdate())

    assert created_kwargs["reconnection"] is False
    client.disconnect.assert_awaited_once()
