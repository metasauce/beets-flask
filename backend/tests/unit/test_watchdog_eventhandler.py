"""Tests for the asyncio watchdog event handler."""

from __future__ import annotations

import asyncio

import pytest
import watchdog.events as watchdog_events

from beets_flask.watchdog.eventhandler import AIOEventHandler


class RecordingHandler(AIOEventHandler):
    def __init__(self, loop):
        super().__init__(loop=loop)
        self.any_events: list[watchdog_events.FileSystemEvent] = []

    async def on_any_event(self, event: watchdog_events.FileSystemEvent):
        self.any_events.append(event)


@pytest.mark.parametrize("event_type", ["attrib", "unknown_future_event"])
async def test_dispatch_unknown_event_type_does_not_raise(event_type):
    """Event types without a dedicated handler must not kill the observer."""
    handler = RecordingHandler(asyncio.get_running_loop())
    event = watchdog_events.FileSystemEvent(src_path="/inbox/album/track.mp3")
    event.event_type = event_type

    handler.dispatch(event)

    await asyncio.sleep(0.01)
    assert handler.any_events == [event]
