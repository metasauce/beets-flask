import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute

from beets_flask.server.exceptions import IntegrityError, NotFoundError
from beets_flask.server.routes.deps import get_library
from beets_flask.server.routes.library import audio, stats


def install_library(monkeypatch, get_item, close=lambda: None):
    lib = SimpleNamespace(get_item=get_item, _close=close)
    monkeypatch.setattr(audio, "_open_library", lambda _: lib)


async def test_audio_lookup_does_not_block_loop_and_closes_on_worker_thread(
    tmp_path, monkeypatch
):
    audio_file = tmp_path / "sample.mp3"
    audio_file.touch()
    started = threading.Event()
    threads = []

    def get_item(_item_id):
        threads.append(threading.get_ident())
        started.set()
        time.sleep(0.15)
        return SimpleNamespace(path=str(audio_file))

    async def stream_file(_path):
        yield b"audio"

    async def transcode(_path):
        return stream_file(_path)

    install_library(
        monkeypatch, get_item, lambda: threads.append(threading.get_ident())
    )
    monkeypatch.setattr(audio, "transcode_to_webm", transcode)
    loop_thread = threading.get_ident()
    task = asyncio.create_task(audio.item_audio(17))

    assert await asyncio.to_thread(started.wait, 1)
    await asyncio.sleep(0.02)
    assert not task.done()
    response = await task
    assert response.media_type == "audio/webm"
    assert len(threads) == 2
    assert threads[0] == threads[1] != loop_thread


async def test_audio_preserves_missing_item_and_file_errors(tmp_path, monkeypatch):
    missing = tmp_path / "missing.mp3"
    for get_item, error in [
        (lambda _id: None, NotFoundError),
        (lambda _id: SimpleNamespace(path=str(missing)), IntegrityError),
    ]:
        install_library(monkeypatch, get_item)
        with pytest.raises(error):
            await audio.item_audio(17)


def test_audio_and_stats_do_not_open_a_request_library():
    routes = [*audio.audio_router.routes, *stats.stats_router.routes]
    dependencies = {
        dependency.call
        for route in routes
        if isinstance(route, APIRoute)
        for dependency in route.dependant.dependencies
    }
    assert get_library not in dependencies


async def test_audio_lookup_closes_library_after_query_error(monkeypatch):
    threads = []

    def get_item(_item_id):
        threads.append(threading.get_ident())
        raise RuntimeError("query failed")

    install_library(
        monkeypatch, get_item, lambda: threads.append(threading.get_ident())
    )
    with pytest.raises(RuntimeError, match="query failed"):
        await audio.run_in_threadpool(audio._item_audio_path, 17)
    assert len(threads) == 2
    assert threads[0] == threads[1]
