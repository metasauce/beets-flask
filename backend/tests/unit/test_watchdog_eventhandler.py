"""Unit tests for the async watchdog event handler."""

import asyncio

from watchdog.events import FileAttribEvent, FileCreatedEvent

from beets_flask.watchdog.eventhandler import AIOEventHandler


class RecordingHandler(AIOEventHandler):
    def __init__(self, loop):
        super().__init__(loop)
        self.seen: list[str] = []

    async def on_any_event(self, event):
        self.seen.append(event.event_type)

    async def on_created(self, event):
        self.seen.append("on_created")


async def _drain(loop: asyncio.AbstractEventLoop):
    # dispatch() schedules via call_soon_threadsafe, give the loop a few turns
    for _ in range(5):
        await asyncio.sleep(0)


async def test_dispatch_ignores_event_types_without_a_handler():
    """Event types watchdog emits that we do not map (e.g. ``attrib``) must
    not raise, otherwise the observer thread dies and the inbox stops being
    watched."""
    loop = asyncio.get_running_loop()
    handler = RecordingHandler(loop)

    handler.dispatch(FileAttribEvent("/inbox/album/track.mp3"))
    await _drain(loop)

    assert handler.seen == []


async def test_dispatch_still_routes_known_event_types():
    loop = asyncio.get_running_loop()
    handler = RecordingHandler(loop)

    handler.dispatch(FileCreatedEvent("/inbox/album"))
    await _drain(loop)

    assert sorted(handler.seen) == ["created", "on_created"]
