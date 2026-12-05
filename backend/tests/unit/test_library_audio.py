import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from beets_flask.server.exceptions import IntegrityError, NotFoundError
from beets_flask.server.routes.deps import get_library
from beets_flask.server.routes.library import audio, stats


@pytest.mark.asyncio
async def test_item_audio_lookup_does_not_block_loop_and_closes_on_worker_thread(
    tmp_path, monkeypatch
):
    audio_file = tmp_path / "sample.mp3"
    audio_file.touch()
    started = threading.Event()
    worker_threads = []

    class SlowLibrary:
        def get_item(self, item_id):
            worker_threads.append(threading.get_ident())
            started.set()
            time.sleep(0.15)
            return SimpleNamespace(path=str(audio_file))

        def _close(self):
            worker_threads.append(threading.get_ident())

    monkeypatch.setattr(audio, "_open_library", lambda config: SlowLibrary())

    async def stream_file(_path):
        yield b"audio"

    async def transcode(_path):
        return stream_file(_path)

    monkeypatch.setattr(audio, "transcode_to_webm", transcode)
    event_loop_thread = threading.get_ident()
    route_task = asyncio.create_task(audio.item_audio(17))

    assert await asyncio.to_thread(started.wait, 1)
    await asyncio.sleep(0.02)
    assert not route_task.done()

    response = await route_task

    assert response.media_type == "audio/webm"
    assert len(worker_threads) == 2
    assert worker_threads[0] == worker_threads[1]
    assert worker_threads[0] != event_loop_thread


@pytest.mark.asyncio
async def test_item_audio_preserves_missing_item_and_file_errors(tmp_path, monkeypatch):
    class MissingItemLibrary:
        def get_item(self, item_id):
            return None

        def _close(self):
            pass

    monkeypatch.setattr(audio, "_open_library", lambda config: MissingItemLibrary())
    with pytest.raises(NotFoundError):
        await audio.item_audio(17)

    missing_file = tmp_path / "missing.mp3"

    class MissingFileLibrary:
        def get_item(self, item_id):
            return SimpleNamespace(path=str(missing_file))

        def _close(self):
            pass

    monkeypatch.setattr(audio, "_open_library", lambda config: MissingFileLibrary())
    with pytest.raises(IntegrityError):
        await audio.item_audio(17)


def test_audio_and_stats_routes_do_not_open_a_request_library():
    routes = [*audio.audio_router.routes, *stats.stats_router.routes]
    dependencies = {
        dependency.call
        for route in routes
        if isinstance(route, APIRoute)
        for dependency in route.dependant.dependencies
    }

    assert get_library not in dependencies


@pytest.mark.asyncio
async def test_item_audio_lookup_closes_library_after_query_error(monkeypatch):
    worker_threads = []

    class FailingLibrary:
        def get_item(self, item_id):
            worker_threads.append(threading.get_ident())
            raise RuntimeError("query failed")

        def _close(self):
            worker_threads.append(threading.get_ident())

    monkeypatch.setattr(audio, "_open_library", lambda config: FailingLibrary())

    with pytest.raises(RuntimeError, match="query failed"):
        await audio.run_in_threadpool(audio._item_audio_path, 17)

    assert len(worker_threads) == 2
    assert worker_threads[0] == worker_threads[1]
