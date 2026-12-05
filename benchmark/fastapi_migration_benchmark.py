#!/usr/bin/env python3
"""Run an external-Uvicorn HTTP benchmark against one Beets Flask revision.

This file uses only Python's standard library at runtime. Run it from any
checkout with that checkout's Python environment, e.g.:

  python benchmark/fastapi_migration_benchmark.py setup-fixture \
      --target /tmp/bf-bench-fixture --tracks 4000 --albums 500
  python benchmark/fastapi_migration_benchmark.py run \
      --backend /tmp/bf-candidate/backend --data /tmp/bf-bench-fixture \
      --output /tmp/candidate.json --label candidate

The fixture command uses Beets from the current environment to create metadata
and hardlinks copies of the repository's tiny test MP3. The run command starts
and always stops a real single-worker Uvicorn subprocess on loopback.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import http.client
import json
import os
import platform
import random
import re
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import time
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_BODY_BYTES = 16 * 1024 * 1024
STREAM_BYTES = 64 * 1024
REQUEST_TIMEOUT = 10.0


def percentile(values: list[float], percentile_value: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * percentile_value)))
    return round(ordered[index], 3)


def request(
    url: str, timeout: float = REQUEST_TIMEOUT, body_limit: int = MAX_BODY_BYTES
) -> dict[str, Any]:
    """Fetch one URL and measure through response body consumption."""
    parsed = urllib.parse.urlsplit(url)
    connection = http.client.HTTPConnection(
        parsed.hostname, parsed.port, timeout=timeout
    )
    started = time.perf_counter()
    ttfb: float | None = None
    body = b""
    status = 0
    headers: dict[str, str] = {}
    error: str | None = None
    try:
        connection.request(
            "GET", urllib.parse.urlunsplit(("", "", parsed.path, parsed.query, ""))
        )
        response = connection.getresponse()
        ttfb = (time.perf_counter() - started) * 1000
        status = response.status
        headers = {key.lower(): value for key, value in response.getheaders()}
        body = response.read(body_limit + 1)
        if len(body) > body_limit:
            error = f"response exceeded {body_limit} byte body cap"
    except (OSError, TimeoutError, http.client.HTTPException) as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        connection.close()
    finished = time.perf_counter()
    return {
        "status": status,
        "latency_ms": (finished - started) * 1000,
        "ttfb_ms": ttfb,
        "transfer_ms": ((finished - started) * 1000 - ttfb)
        if ttfb is not None
        else None,
        "bytes": len(body),
        "headers": headers,
        "body": body,
        "error": error,
    }


def setup_fixture(args: argparse.Namespace) -> None:
    """Build a deterministic Beets fixture without network lookups."""
    try:
        from beets.library import Album, Item, Library  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "setup-fixture requires Beets installed in this Python"
        ) from exc

    target = Path(args.target).resolve()
    if target.exists() and any(target.iterdir()) and not args.force:
        raise SystemExit(
            f"fixture target is not empty: {target} (use --force to replace)"
        )
    if target.exists() and args.force:
        shutil.rmtree(target)
    reuse_beets = Path(args.reuse_beets_db).resolve() if args.reuse_beets_db else None
    reuse_app = Path(args.reuse_app_db).resolve() if args.reuse_app_db else None
    if bool(reuse_beets) != bool(reuse_app):
        raise SystemExit(
            "--reuse-beets-db and --reuse-app-db must be supplied together"
        )

    music = target / "music"
    beets_dir = target / "beets"
    runtime = target / "runtime-template"
    music.mkdir(parents=True)
    beets_dir.mkdir(parents=True)
    runtime.mkdir(parents=True)
    if reuse_beets and reuse_app:
        if not reuse_beets.is_file() or not reuse_app.is_file():
            raise SystemExit("both read-only source database files must exist")
        library_path = beets_dir / "library.db"
        shutil.copyfile(reuse_beets, library_path)
        shutil.copyfile(reuse_app, runtime / "beets-flask-sqlite.db")
        beets_config = (
            f"plugins: []\nlibrary: {library_path}\ndirectory: {music}\n"
            "import:\n  move: no\n  copy: yes\n"
        )
        (beets_dir / "config.yaml").write_text(beets_config, encoding="utf-8")
        (runtime / "config.yaml").write_text(
            "gui:\n  num_preview_workers: 1\n  terminal:\n    enabled: false\n",
            encoding="utf-8",
        )
        with sqlite3.connect(f"file:{library_path}?mode=ro", uri=True) as db:
            tracks = db.execute("SELECT count(*) FROM items").fetchone()[0]
            albums = db.execute("SELECT count(*) FROM albums").fetchone()[0]
            artists = db.execute(
                "SELECT count(DISTINCT albumartist) FROM albums"
            ).fetchone()[0]
            genres = db.execute(
                "SELECT count(DISTINCT genre) FROM albums "
                "WHERE genre IS NOT NULL AND genre != ''"
            ).fetchone()[0]
        manifest = {
            "tracks": tracks,
            "albums": albums,
            "artists": artists,
            "genres": genres,
            "source": (
                "copied read-only benchmark database inputs; "
                "music media intentionally not copied"
            ),
            "source_database_names": [reuse_beets.name, reuse_app.name],
            "source_database_sha256": {
                "beets": hashlib.sha256(library_path.read_bytes()).hexdigest(),
                "beets_flask": hashlib.sha256(
                    (runtime / "beets-flask-sqlite.db").read_bytes()
                ).hexdigest(),
            },
            "track_paths_are_accessible": False,
            "library_bytes": library_path.stat().st_size,
            "app_database_bytes": (runtime / "beets-flask-sqlite.db").stat().st_size,
        }
        (target / "fixture.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "fixture": str(target),
                    **manifest,
                    "fixture_manifest": str(target / "fixture.json"),
                },
                indent=2,
            )
        )
        return

    source = (
        Path(args.source_audio).resolve()
        if args.source_audio
        else Path(__file__).resolve().parents[1] / "backend/tests/data/audio/test.mp3"
    )
    if not source.is_file():
        raise SystemExit(f"fixture source audio not found: {source}")
    if args.tracks < 1000 or args.albums < 100 or args.tracks < args.albums:
        raise SystemExit(
            "fixture requires at least 1000 tracks, 100 albums, and tracks >= albums"
        )
    cover_source = (
        Path(__file__).resolve().parents[1] / "backend/tests/data/audio/cover.png"
    )
    cover = target / "cover.png"
    if cover_source.is_file():
        shutil.copyfile(cover_source, cover)
    else:
        # One-pixel PNG, used only if the checkout no longer carries the sample cover.
        import base64

        cover.write_bytes(
            base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l2cAAAAASUVORK5CYII="
            )
        )

    # Keep the seed on the fixture filesystem so every track can use a hardlink
    # even when the checkout and temporary fixture directory are on different mounts.
    seed_audio = target / ".benchmark-source.mp3"
    shutil.copyfile(source, seed_audio)
    library_path = beets_dir / "library.db"
    beets_config = (
        f"plugins: []\nlibrary: {library_path}\ndirectory: {music}\n"
        "import:\n  move: no\n  copy: yes\n"
    )
    (beets_dir / "config.yaml").write_text(beets_config, encoding="utf-8")
    (runtime / "config.yaml").write_text(
        "gui:\n  num_preview_workers: 1\n  terminal:\n    enabled: false\n",
        encoding="utf-8",
    )
    # Used by each revision's per-run server directory; no inbox or remote service.
    (target / "fixture.json").write_text(
        json.dumps(
            {
                "tracks": args.tracks,
                "albums": args.albums,
                "source_audio": str(source),
                "source_audio_bytes": source.stat().st_size,
                "track_paths_are_hardlinks": True,
                "albums_per_artist": 5,
                "genres": 20,
                "cover": str(cover),
                "generated_utc": datetime.now(UTC).isoformat(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    # Build albums/tracks via the supported Beets library API; no autotagger runs.
    from beets.library import Item, Library

    lib = Library(path=library_path, directory=str(music))
    item_paths: list[tuple[int, str]] = []
    try:
        for album_num in range(args.albums):
            artist_num = album_num % max(1, args.albums // 5)
            artist = f"Benchmark Artist {artist_num:04d}"
            album_title = f"Benchmark Album {album_num:05d}"
            base_tracks, extra_tracks = divmod(args.tracks, args.albums)
            tracks_in_album = base_tracks + (1 if album_num < extra_tracks else 0)
            first_track = album_num * base_tracks + min(album_num, extra_tracks)
            items = []
            for track_offset in range(tracks_in_album):
                track_num = first_track + track_offset
                path = (
                    music
                    / f"artist-{artist_num:04d}"
                    / f"album-{album_num:05d}"
                    / f"track-{track_offset + 1:02d}.mp3"
                )
                path.parent.mkdir(parents=True, exist_ok=True)
                os.link(seed_audio, path)
                genre = f"Benchmark Genre {track_num % 20:02d}"
                items.append(
                    Item(
                        title=f"Benchmark Track {track_num:06d}",
                        artist=artist,
                        albumartist=artist,
                        album=album_title,
                        genre=genre,
                        genres=[genre],
                        year=2000 + album_num % 25,
                        track=track_offset + 1,
                        tracktotal=tracks_in_album,
                        length=180.0 + track_offset,
                        path=str(path),
                    )
                )
            album = lib.add_album(items)
            album.artpath = str(cover)
            album.store()
            item_paths.extend(
                (int(item.id), str(path))
                for item, path in zip(
                    items,
                    (
                        music
                        / f"artist-{artist_num:04d}"
                        / f"album-{album_num:05d}"
                        / f"track-{offset + 1:02d}.mp3"
                        for offset in range(tracks_in_album)
                    ),
                    strict=True,
                )
            )
    finally:
        lib._close()

    # Beets normally stores library-relative path blobs. The web API's artwork,
    # audio and full item serialization use paths directly, so make this fixture's
    # media paths absolute and stable for those externally visible routes.
    with sqlite3.connect(library_path) as connection:
        connection.executemany(
            "UPDATE items SET path = ? WHERE id = ?",
            (
                (sqlite3.Binary(os.fsencode(path)), item_id)
                for item_id, path in item_paths
            ),
        )

    print(
        json.dumps(
            {
                "fixture": str(target),
                "tracks": args.tracks,
                "albums": args.albums,
                "artists": max(1, args.albums // 5),
                "genres": 20,
                "library_bytes": library_path.stat().st_size,
                "unique_audio_bytes": source.stat().st_size,
                "allocated_audio_bytes_approx": source.stat().st_size,
                "music_file_count": args.tracks,
                "fixture_manifest": str(target / "fixture.json"),
            },
            indent=2,
        )
    )


def git_revision(backend: Path) -> str | None:
    root = backend.parent if backend.name == "backend" else backend
    try:
        return subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def uvicorn_version(python: str) -> str | None:
    try:
        return subprocess.check_output(
            [python, "-c", "import uvicorn; print(uvicorn.__version__)"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def cpu_description() -> str | None:
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        for line in cpuinfo.read_text(errors="replace").splitlines():
            if line.lower().startswith(("model name", "hardware", "cpu model")):
                return line.split(":", 1)[-1].strip()
    return platform.processor() or None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def prepare_frontend_link(backend: Path, frontend: Path | None) -> Path | None:
    """Expose the same externally supplied build at the app's relative path."""
    expected = (backend / "../frontend/dist").resolve()
    if frontend is None:
        return None
    source = frontend.resolve()
    if not source.is_dir():
        raise SystemExit(f"frontend build does not exist: {source}")
    if expected.exists():
        if expected.resolve() != source:
            raise SystemExit(
                f"worktree already has a different frontend build at {expected}"
            )
        return None
    expected.parent.mkdir(parents=True, exist_ok=True)
    expected.symlink_to(source, target_is_directory=True)
    return expected


def summarize(requests: list[dict[str, Any]], elapsed: float) -> dict[str, Any]:
    latencies = [float(item["latency_ms"]) for item in requests]
    ttfb = [float(item["ttfb_ms"]) for item in requests if item["ttfb_ms"] is not None]
    transfers = [
        float(item["transfer_ms"])
        for item in requests
        if item["transfer_ms"] is not None
    ]
    errors = [item for item in requests if item["error"]]
    return {
        "requests": len(requests),
        "success": sum(
            1 for item in requests if item["status"] == 200 and not item["error"]
        ),
        "errors": len(errors)
        + sum(
            1
            for item in requests
            if item["status"] not in (0, 200) and not item["error"]
        ),
        "timeouts": sum(
            1
            for item in errors
            if "Timeout" in item["error"] or "timed out" in item["error"].lower()
        ),
        "throughput_rps": round(len(requests) / elapsed, 3) if elapsed else 0,
        "latency_ms": {
            "min": round(min(latencies), 3) if latencies else None,
            "mean": round(statistics.fmean(latencies), 3) if latencies else None,
            "p50": percentile(latencies, 0.50),
            "p95": percentile(latencies, 0.95),
            "p99": percentile(latencies, 0.99),
        },
        "time_to_first_byte_ms": {
            "p50": percentile(ttfb, 0.50),
            "p95": percentile(ttfb, 0.95),
        },
        "transfer_ms": {
            "p50": percentile(transfers, 0.50),
            "p95": percentile(transfers, 0.95),
        },
        "sample_statuses": dict(
            sorted(
                (str(code), sum(1 for item in requests if item["status"] == code))
                for code in {item["status"] for item in requests}
            )
        ),
        "error_samples": [item["error"] for item in errors[:5]],
        "latencies_ms_raw": [round(value, 3) for value in latencies],
    }


async def hit_endpoint(base_url: str, endpoint: dict[str, str]) -> dict[str, Any]:
    item = await asyncio.to_thread(
        request,
        base_url + endpoint["path"],
        REQUEST_TIMEOUT,
        STREAM_BYTES if endpoint.get("stream") else MAX_BODY_BYTES,
    )
    # Do not keep response bodies in measurement arrays.
    item.pop("body", None)
    item.pop("headers", None)
    item["endpoint"] = endpoint["name"]
    return item


async def phase(
    base_url: str,
    endpoints: list[dict[str, str]],
    duration: float,
    concurrency: int,
    max_requests: int,
    collect: bool,
) -> tuple[list[dict[str, Any]], float]:
    deadline = time.monotonic() + duration
    results: list[dict[str, Any]] = []
    count = 0
    lock = asyncio.Lock()
    selector = random.Random(4601)

    async def worker(worker_id: int) -> None:
        nonlocal count
        while time.monotonic() < deadline:
            async with lock:
                if count >= max_requests:
                    return
                count += 1
                endpoint = endpoints[selector.randrange(len(endpoints))]
            result = await hit_endpoint(base_url, endpoint)
            if collect:
                results.append(result)

    started = time.monotonic()
    await asyncio.gather(*(worker(index) for index in range(concurrency)))
    elapsed = time.monotonic() - started
    return results, elapsed


def app_lifecycle(args: argparse.Namespace) -> dict[str, Any]:
    backend = Path(args.backend).resolve()
    data = Path(args.data).resolve()
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    label = args.label or backend.parent.name
    runtime = data / "runs" / label
    runtime.mkdir(parents=True, exist_ok=True)
    run_beets = runtime / "beets"
    shutil.copytree(data / "beets", run_beets, dirs_exist_ok=True)
    beets_config_path = run_beets / "config.yaml"
    beets_config = beets_config_path.read_text(encoding="utf-8")
    beets_config = beets_config.replace(
        str(data / "beets/library.db"), str(run_beets / "library.db")
    )
    beets_config_path.write_text(beets_config, encoding="utf-8")
    shutil.copyfile(data / "runtime-template/config.yaml", runtime / "config.yaml")
    app_database_template = data / "runtime-template/beets-flask-sqlite.db"
    if app_database_template.is_file():
        shutil.copyfile(app_database_template, runtime / "beets-flask-sqlite.db")
    home = runtime / "home"
    home.mkdir(exist_ok=True)
    frontend_link = prepare_frontend_link(
        backend, Path(args.frontend_dist) if args.frontend_dist else None
    )
    # Keep virtualenv interpreter symlinks intact: resolving .venv/bin/python
    # can bypass the environment and lose its installed dependency set.
    python = (
        os.path.abspath(args.python)
        if os.sep in args.python
        else (shutil.which(args.python) or args.python)
    )
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(home),
            "BEETSDIR": str(run_beets),
            "BEETSFLASKDIR": str(runtime),
            "IB_SERVER_CONFIG": args.server_config,
            "LOG_LEVEL_BEETSFLASK": "WARNING",
        }
    )
    command = [
        python,
        "-m",
        "uvicorn",
        args.app,
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--workers",
        "1",
        "--loop",
        "asyncio",
        "--log-level",
        "warning",
        "--no-access-log",
    ]
    server_log_path = output.with_suffix(".server.log")
    start = time.perf_counter()
    process: subprocess.Popen[bytes] | None = None
    startup_ms: float | None = None
    try:
        with server_log_path.open("wb") as server_log:
            process = subprocess.Popen(
                command,
                cwd=backend,
                env=env,
                stdout=server_log,
                stderr=subprocess.STDOUT,
            )
            # Avoid warming stats' filesystem-size cache during readiness checks.
            health_url = base_url + "/api_v1/library/albums?n_items=1"
            while time.perf_counter() - start < args.startup_timeout:
                if process.poll() is not None:
                    break
                health = await_request(health_url, timeout=1.0)
                if health["status"] == 200:
                    startup_ms = (time.perf_counter() - start) * 1000
                    break
                time.sleep(0.1)
            if startup_ms is None:
                raise RuntimeError(
                    f"server did not become ready; see {server_log_path}"
                )
            result = run_benchmark(
                args,
                backend,
                data,
                runtime,
                base_url,
                command,
                startup_ms,
                server_log_path,
            )
            return result
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if frontend_link is not None and frontend_link.is_symlink():
            frontend_link.unlink()


def await_request(url: str, timeout: float = REQUEST_TIMEOUT) -> dict[str, Any]:
    return request(url, timeout=timeout)


def run_benchmark(
    args: argparse.Namespace,
    backend: Path,
    data: Path,
    runtime: Path,
    base_url: str,
    command: list[str],
    startup_ms: float,
    server_log: Path,
) -> dict[str, Any]:
    # First statistics request is recorded before preflight so filesystem sizing
    # is genuinely cold; all measured warm requests follow it.
    cold_stats = request(base_url + "/api_v1/library/stats")
    cold_stats_summary = {
        "status": cold_stats["status"],
        "latency_ms": round(cold_stats["latency_ms"], 3),
        "size": (
            json.loads(cold_stats["body"]).get("size")
            if cold_stats["status"] == 200
            else None
        ),
        "note": (
            "first stats request after process start; separate from warm measured runs"
        ),
    }
    skips: list[str] = []
    endpoints: list[dict[str, str]] = []
    checks: dict[str, Any] = {}

    def probe(
        name: str, path: str, validate: Any = None, stream: bool = False
    ) -> dict[str, Any] | None:
        response = request(
            base_url + path, body_limit=STREAM_BYTES if stream else MAX_BODY_BYTES
        )
        ok = (
            response["status"] == 200
            and response["error"] is None
            and (validate(response["body"]) if validate else True)
        )
        checks[name] = {
            "status": response["status"],
            "ok": ok,
            "bytes": response["bytes"],
            "error": response["error"],
        }
        response_body = response["body"]
        if not ok:
            if name == "item_detail" and response["status"] >= 500:
                reason = (
                    f"{name} skipped: full item serialization requires readable "
                    f"backing media (HTTP {response['status']})"
                )
            elif name == "album_artwork" and response["status"] == 302:
                reason = (
                    "album_artwork skipped: album has no local art file and "
                    "redirects to embedded artwork; track media is inaccessible"
                )
            elif name in {"album_artwork", "audio_stream_64KiB"}:
                reason = (
                    f"{name} skipped: local media preflight failed with HTTP "
                    f"{response['status']}; media may be inaccessible"
                )
            else:
                reason = (
                    f"{name} skipped: preflight returned HTTP {response['status']} "
                    "or failed response validation"
                )
            skips.append(reason)
            return None
        endpoint = {"name": name, "path": path}
        if stream:
            endpoint["stream"] = "true"
        endpoints.append(endpoint)
        return {**response, "body": response_body}

    root = probe("frontend_root", "/")
    if root:
        asset_paths = re.findall(
            rb"(?:src|href)=[\"']([^\"']+\.(?:js|css)(?:\?[^\"']*)?)[\"']", root["body"]
        )
        if asset_paths:
            asset_path = asset_paths[0].decode("utf-8")
            if asset_path.startswith("http"):
                asset_path = urllib.parse.urlsplit(asset_path).path
            if not asset_path.startswith("/"):
                asset_path = "/" + asset_path
            probe("frontend_asset", asset_path)
        else:
            skips.append(
                "frontend_asset skipped: no built JS/CSS reference found in GET /"
            )
    else:
        skips.append("frontend_asset skipped: frontend root unavailable")

    album_list = probe(
        "album_list_first",
        "/api_v1/library/albums?n_items=20",
        lambda body: b'"albums"' in body,
    )
    item_list = probe(
        "item_list_first",
        "/api_v1/library/items?n_items=20",
        lambda body: b'"items"' in body,
    )
    probe("stats_warm", "/api_v1/library/stats", lambda body: b'"items"' in body)

    def json_body(response: dict[str, Any]) -> Any:
        try:
            return json.loads(response["body"])
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    if album_list:
        payload = json_body(album_list)
        albums = payload.get("albums", []) if isinstance(payload, dict) else []
        if albums:
            album_id = int(albums[0]["id"])
            album_detail_path = f"/api_v1/library/album/{album_id}"
            probe("album_detail", album_detail_path, lambda body: b'"id"' in body)
            probe("album_artwork", f"/api_v1/library/album/{album_id}/art?size=small")
            next_path = payload.get("next")
            if next_path:
                parsed = urllib.parse.urlsplit(next_path)
                later_path = parsed.path + ("?" + parsed.query if parsed.query else "")
                probe("album_list_later", later_path, lambda body: b'"albums"' in body)
        else:
            skips.append(
                "album_detail/artwork/later page skipped: album first page was empty"
            )
    if item_list:
        payload = json_body(item_list)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if items:
            item_id = int(items[0]["id"])
            probe(
                "item_detail",
                f"/api_v1/library/item/{item_id}",
                lambda body: b'"id"' in body,
            )
        else:
            skips.append("item detail skipped: item first page was empty")
    probe("artist_listing", "/api_v1/library/artists", lambda body: b'"artist"' in body)

    # Artwork and audio behavior are optional on actual contents/tooling.
    if not any(item["name"] == "album_artwork" for item in endpoints):
        skips.append("artwork skipped: no successful local artwork response")
    if shutil.which("ffmpeg"):
        if item_list:
            payload = json_body(item_list)
            items = payload.get("items", []) if isinstance(payload, dict) else []
            if items:
                stream_path = f"/api_v1/library/item/{int(items[0]['id'])}/audio"
                if probe("audio_stream_64KiB", stream_path, stream=True) is None:
                    skips.append("audio streaming skipped: stream preflight failed")
            else:
                skips.append("audio streaming skipped: no item exists")
    else:
        media_note = (
            " and reused library media paths are inaccessible"
            if json.loads((data / "fixture.json").read_text(encoding="utf-8")).get(
                "track_paths_are_accessible"
            )
            is False
            else ""
        )
        skips.append(
            f"audio streaming skipped: ffmpeg executable is unavailable{media_note}"
        )

    if not endpoints:
        raise RuntimeError("no supported HTTP endpoint passed preflight")

    measured: list[dict[str, Any]] = []
    mix_endpoints = list(endpoints)
    for concurrency in (1, 8):
        await_phase(
            mix_endpoints,
            args.warmup,
            concurrency,
            args.max_requests,
            base_url,
            collect=False,
        )
        for run_number in range(1, args.runs + 1):
            samples, elapsed = await_phase(
                mix_endpoints,
                args.duration,
                concurrency,
                args.max_requests,
                base_url,
                collect=True,
            )
            by_endpoint: dict[str, list[dict[str, Any]]] = {}
            for sample in samples:
                by_endpoint.setdefault(sample["endpoint"], []).append(sample)
            endpoint_results = {
                name: summarize(group, elapsed)
                for name, group in sorted(by_endpoint.items())
            }
            all_results = summarize(samples, elapsed)
            measured.append(
                {
                    "scenario": "mixed_closed_loop",
                    "concurrency": concurrency,
                    "run": run_number,
                    "elapsed_s": round(elapsed, 3),
                    "overall": all_results,
                    "by_endpoint": endpoint_results,
                }
            )

    sample = data / "fixture.json"
    return {
        "schema_version": 1,
        "label": args.label,
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "revision": git_revision(backend),
        "backend": str(backend),
        "machine": {
            "os": platform.platform(),
            "machine": platform.machine(),
            "cpu": cpu_description(),
            "cpu_count": os.cpu_count(),
            "python": sys.version,
            "python_executable": sys.executable,
            "uvicorn_version": uvicorn_version(command[0]),
            "filesystem_block_size": os.statvfs(data).f_bsize,
            "fixture_disk_usage_bytes": shutil.disk_usage(data).used,
            "lockfile_sha256": hashlib.sha256(
                (backend / "uv.lock").read_bytes()
            ).hexdigest()
            if (backend / "uv.lock").is_file()
            else None,
        },
        "server": {
            "command": command,
            "host": "127.0.0.1",
            "workers": 1,
            "loop": "asyncio",
            "server_config": args.server_config,
            "environment": {
                "HOME": str(runtime / "home"),
                "BEETSDIR": str(runtime / "beets"),
                "BEETSFLASKDIR": str(runtime),
                "IB_SERVER_CONFIG": args.server_config,
                "LOG_LEVEL_BEETSFLASK": "WARNING",
            },
            "startup_ms": round(startup_ms, 3),
            "server_log": str(server_log),
        },
        "fixture": json.loads(sample.read_text(encoding="utf-8"))
        if sample.exists()
        else None,
        "preflight": checks,
        "cold_stats": cold_stats_summary,
        "measured_runs": measured,
        "optional_skips": sorted(set(skips)),
        "resource_use": (
            "CPU/RSS not collected; stdlib process monitoring is not portable "
            "across the target platforms"
        ),
        "request_limits": {
            "timeout_seconds": REQUEST_TIMEOUT,
            "max_requests_per_phase": args.max_requests,
            "body_limit_bytes": MAX_BODY_BYTES,
            "stream_bytes": STREAM_BYTES,
        },
    }


def await_phase(
    endpoints: list[dict[str, str]],
    duration: float,
    concurrency: int,
    max_requests: int,
    base_url: str,
    collect: bool,
) -> tuple[list[dict[str, Any]], float]:
    return asyncio.run(
        phase(base_url, endpoints, duration, concurrency, max_requests, collect)
    )


def run_command(args: argparse.Namespace) -> None:
    result = app_lifecycle(args)
    output = Path(args.output).resolve()
    output.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "output": str(output),
                "revision": result["revision"],
                "startup_ms": result["server"]["startup_ms"],
                "measured_runs": len(result["measured_runs"]),
                "optional_skips": result["optional_skips"],
            },
            indent=2,
        )
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    fixture = subparsers.add_parser(
        "setup-fixture", help="generate a local deterministic Beets fixture"
    )
    fixture.add_argument("--target", required=True)
    fixture.add_argument("--tracks", type=int, default=4000)
    fixture.add_argument("--albums", type=int, default=500)
    fixture.add_argument("--source-audio")
    fixture.add_argument(
        "--reuse-beets-db",
        help="read-only source Beets DB to copy into the disposable fixture",
    )
    fixture.add_argument(
        "--reuse-app-db",
        help="read-only source Beets Flask DB to copy into the disposable fixture",
    )
    fixture.add_argument("--force", action="store_true")
    fixture.set_defaults(func=setup_fixture)

    run = subparsers.add_parser(
        "run", help="run one revision using an external loopback Uvicorn process"
    )
    run.add_argument(
        "--backend", required=True, help="backend directory of this revision"
    )
    run.add_argument("--data", required=True, help="fixture generated by setup-fixture")
    run.add_argument("--output", required=True, help="JSON output path")
    run.add_argument("--label", default="revision")
    run.add_argument(
        "--python",
        default=sys.executable,
        help="revision's isolated Python interpreter",
    )
    run.add_argument("--app", default="beets_flask.server.app:create_app")
    run.add_argument("--server-config", default="dev_docker")
    run.add_argument(
        "--frontend-dist",
        help="optional shared frontend build to symlink as ../frontend/dist",
    )
    run.add_argument("--startup-timeout", type=float, default=45)
    run.add_argument("--warmup", type=float, default=10)
    run.add_argument("--duration", type=float, default=30)
    run.add_argument("--runs", type=int, default=5)
    run.add_argument("--max-requests", type=int, default=100000)
    run.set_defaults(func=run_command)
    args = parser.parse_args()
    if args.command == "run" and (
        args.duration <= 0 or args.runs < 1 or args.warmup < 0 or args.max_requests < 1
    ):
        parser.error(
            "duration and runs must be positive, warmup nonnegative, "
            "max-requests positive"
        )
    return args


def main() -> None:
    args = parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
