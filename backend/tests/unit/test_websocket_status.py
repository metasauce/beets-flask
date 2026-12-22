from unittest.mock import AsyncMock, MagicMock

import pytest

from beets_flask.server.websocket.status import FileSystemUpdate, send_status_update


@pytest.mark.parametrize("fail_on", [None, "connect", "call"])
async def test_send_status_update_disconnects_on_errors(monkeypatch, fail_on):
    client = MagicMock()
    client.connect = AsyncMock(
        side_effect=ConnectionError("server unavailable")
        if fail_on == "connect"
        else None
    )
    client.call = AsyncMock(
        side_effect=TimeoutError("call timed out") if fail_on == "call" else None
    )
    client.disconnect = AsyncMock()

    created_kwargs = {}

    def make_client(**kwargs):
        created_kwargs.update(kwargs)
        return client

    monkeypatch.setattr(
        "beets_flask.server.websocket.status.socketio.AsyncClient", make_client
    )

    expected_exc = {
        "connect": ConnectionError,
        "call": TimeoutError,
    }.get(fail_on)
    if expected_exc is not None:
        with pytest.raises(expected_exc):
            await send_status_update(FileSystemUpdate())
    else:
        await send_status_update(FileSystemUpdate())

    assert created_kwargs["reconnection"] is False
    client.connect.assert_awaited_once()
    if fail_on == "connect":
        client.call.assert_not_awaited()
    else:
        client.call.assert_awaited_once()
    client.disconnect.assert_awaited_once()
