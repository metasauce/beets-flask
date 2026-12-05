# Quart-to-FastAPI benchmark results

## Latest rerun summary

Reran **both** revisions after upstream fixes landed, using fresh worktrees/environments and the same database fixture. The updated candidate is `2a207ab2995cd530285112885704eb3de7b0bcf7`; the baseline remains `eb678e2737436b91846d7865ab758612567b644a`.

At concurrency 1, overall performance is effectively unchanged: mixed p95 is up 1.0% and throughput down 0.4%. At concurrency 8, most paths are faster, but the first-page item-list route remains a severe, reproducible regression and dominates the mix: its p95 is **2,371 ms vs 545 ms** (+335%), overall p95 is **2,203 ms vs 434 ms** (+408%), and throughput falls **44%**. The item-list regression repeated in all five measured runs. The upstream fixes did not resolve it in this run; it merits investigation.

App spawn-to-ready time was 1,568 ms baseline vs 1,637 ms candidate (+4.4%), one observation per revision. This is not a material change by the 10% band, but startup timing is noisy and should not be overinterpreted.

This remains a partial workload comparison. The frontend build and accessible music files were unavailable. Frontend, audio, artwork and full item-detail paths were skipped. Stats reported media size `0`, so filesystem-size work does not represent a populated media tree.

## Revisions and environment

- **Quart baseline:** `eb678e2737436b91846d7865ab758612567b644a` (merge base of `main` and `feat/fastapi`; `v2.0.0`).
- **FastAPI candidate:** `2a207ab2995cd530285112885704eb3de7b0bcf7` (`feat/fastapi` HEAD at rerun time; includes the recently pulled upstream fixes).
- **Machine:** Linux 7.2.12 OrbStack, aarch64, 14 logical CPUs. CPU model was unavailable to the harness.
- **Python:** 3.12.13; **Uvicorn:** 0.54.0. Both used one Uvicorn worker, `asyncio`, loopback, and `dev_docker` server config. Runs were sequential.
- **Lockfiles:** independently installed from each worktree's `uv.lock`; candidate SHA-256 `2d6fb8ebe4e842516f7b0c8bd757af0772aa1c00e69f5293d776e5c098e9eba8`; baseline SHA-256 `4139172ac5bc05f9e4fb1912e9fe033bd2480e33eddec1c98a1190d100872bbd`.
- **Uvicorn command shape:** `.venv/bin/python -m uvicorn beets_flask.server.app:create_app --factory --host 127.0.0.1 --port <ephemeral> --workers 1 --loop asyncio --log-level warning --no-access-log`.

Startup is measured from process spawn until a successful HTTP readiness request to `/api_v1/library/albums?n_items=1`; it is not an isolated Python-import timing. The new worktrees used fresh virtual environments; startup values from this rerun should be compared only within this baseline/candidate pair.

## Dataset and method

Reused read-only source databases, copied to disposable per-run locations:

- `local_data/config/beets/library_for_benchmark.db` — 18,583 tracks, 1,811 albums, 1,001 distinct album artists, 553 genres; 23,924,736 bytes.
- `local_data/config/beets-flask/beets-flask-sqlite-for-benchmark.db` — 23,015,424 bytes.
- SHA-256: Beets DB `e1a58621ff446a36d5b70e2efbf81f0cae62a8f903403a7d114faf682c2380b7`; Beets Flask DB `f2511d7bbc57be636d072bcfea09442a6b273df8bdd2b80ff6d7083033b91c15`.

Both revisions used the same copied database contents. Music files were intentionally not copied and their recorded paths are inaccessible. Validated routes in the mixed request set were album detail, first/later album lists, first item list, artist listing, and warm library stats. Each revision ran a 10-second warm-up plus five 30-second closed-loop runs at concurrency 1 and 8. Requests used a 10-second timeout. There were zero errors and zero timeouts in all measured runs.

Preflight confirmed the expected database-backed routes returned HTTP 200 on both revisions. Skipped on both: frontend root/asset (HTTP 404; no shared built frontend artifact), full item detail (HTTP 500 when it tried to read missing media), local artwork (no available local art; embedded-art route redirected), and audio streaming (FFmpeg unavailable and media paths inaccessible). Those preflight failures are not counted as measured route regressions.

## Results

Values are medians across the five measured runs for each concurrency. Percent changes are candidate vs baseline; lower latency and higher throughput are better. The reported p95 and throughput are the median of each run's values. Errors/timeouts are totals across the five runs.

### App startup and cold stats

| Metric | Baseline | FastAPI candidate | Change |
|---|---:|---:|---:|
| Spawn-to-ready startup | 1,567.541 ms | 1,636.860 ms | +4.4% latency |
| First `/api_v1/library/stats` after process start | 9.166 ms | 8.547 ms | -6.8% latency |
| Stats reported filesystem size | 0 | 0 | Same; empty/unavailable media tree |

### Mixed-workload overall

| Concurrency | Baseline p95 | Candidate p95 | Change | Baseline throughput | Candidate throughput | Change |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 124.550 ms | 125.820 ms | +1.0% | 34.917 req/s | 34.791 req/s | -0.4% |
| 8 | 433.661 ms | 2,203.427 ms | +408.1% | 35.094 req/s | 19.643 req/s | -44.0% |

Concurrency 1 shows no material overall change. At concurrency 8, overall p95 was higher in all five candidate runs (2,177.868–2,231.753 ms) than all five baseline runs (428.114–460.877 ms). The route-level results identify the first item-list request as the main driver.

### Per-route p95 (milliseconds)

| Route/scenario | Concurrency | Baseline | Candidate | Change |
|---|---:|---:|---:|---:|
| Album detail | 1 | 1.517 | 1.490 | -1.8% |
| Album list, first page | 1 | 5.694 | 5.553 | -2.5% |
| Album list, later page | 1 | 5.674 | 5.658 | -0.3% |
| Artist listing | 1 | 20.642 | 20.212 | -2.1% |
| Item list, first page | 1 | 130.394 | 128.152 | -1.7% |
| Warm stats | 1 | 8.087 | 7.036 | -13.0% |
| Album detail | 8 | 413.714 | 11.603 | -97.2% |
| Album list, first page | 8 | 413.850 | 25.858 | -93.8% |
| Album list, later page | 8 | 425.011 | 28.174 | -93.4% |
| Artist listing | 8 | 434.504 | 52.201 | -88.0% |
| **Item list, first page** | **8** | **544.775** | **2,370.633** | **+335.2%** |
| Warm stats | 8 | 411.197 | 24.092 | -94.1% |

Candidate high-concurrency item-list p95 ranged 2,303–2,422 ms across runs; baseline ranged 532–550 ms. This route passed preflight and its measured requests returned successfully, so inaccessible track files do not explain this measured regression. Other concurrency-8 route improvements also repeated, but do not compensate for the item-list slowdown in the mixed result.

## Reproduction

The single-file runner is `benchmark/fastapi_migration_benchmark.py`. It starts a real external Uvicorn process bound to loopback and accepts the revision's backend directory/interpreter. Example commands for this rerun:

```sh
git worktree add --detach /tmp/bf-benchmark-baseline-rerun eb678e2737436b91846d7865ab758612567b644a
git worktree add --detach /tmp/bf-benchmark-candidate-rerun 2a207ab2995cd530285112885704eb3de7b0bcf7
uv sync --project /tmp/bf-benchmark-baseline-rerun/backend --frozen --python 3.12
uv sync --project /tmp/bf-benchmark-candidate-rerun/backend --frozen --python 3.12

# Reuse the same read-only database inputs; the fixture setup copies them.
backend/.venv/bin/python benchmark/fastapi_migration_benchmark.py setup-fixture \
  --target /tmp/beets-flask-reused-fixture \
  --reuse-beets-db local_data/config/beets/library_for_benchmark.db \
  --reuse-app-db local_data/config/beets-flask/beets-flask-sqlite-for-benchmark.db

# Run sequentially, with each revision's own environment.
backend/.venv/bin/python benchmark/fastapi_migration_benchmark.py run \
  --backend /tmp/bf-benchmark-baseline-rerun/backend \
  --python /tmp/bf-benchmark-baseline-rerun/backend/.venv/bin/python \
  --data /tmp/beets-flask-reused-fixture \
  --output benchmark/results/quart-baseline-rerun-2a207.json \
  --label baseline-rerun --warmup 10 --duration 30 --runs 5

backend/.venv/bin/python benchmark/fastapi_migration_benchmark.py run \
  --backend /tmp/bf-benchmark-candidate-rerun/backend \
  --python /tmp/bf-benchmark-candidate-rerun/backend/.venv/bin/python \
  --data /tmp/beets-flask-reused-fixture \
  --output benchmark/results/fastapi-candidate-2a207.json \
  --label candidate-rerun --warmup 10 --duration 30 --runs 5
```

The frontend build is omitted because no shared artifact was available; the runner records optional skips. `setup-fixture` can also generate a synthetic local library instead of reusing DBs, but streaming/artwork timings require accessible media and optional FFmpeg. Each JSON output records revision, lockfile hash, environment, startup, preflight, cold stats, raw per-run/per-route measurements, failures, skips, and request limits. The runner writes a companion `.server.log` file.

## Raw outputs and limitations

Current rerun outputs:

- `benchmark/results/quart-baseline-rerun-2a207.json`
- `benchmark/results/fastapi-candidate-2a207.json`
- Companion logs use the same names with `.server.log` suffixes.

The earlier comparison files are preserved as `quart-baseline.json` and `fastapi-candidate.json` (candidate `1b5cb065`); they are superseded by the rerun above.
## First-Page Item Trouble Shooting


Seems this is due to concurrency.
This was not a problem in quart, because we did this via sync code, thus effectively
serializing the requests.

Asynchronously listing all items is an expensive DB operation (especially sorting, given no index).
Stacking 8 of these requests in parallel likely hits DB IO limits.
We isolated a bit, and allowing only one DB interaction at a time mitigates quite well.

But this is not a production ready design choice, as things like the audio streaming
might have long-lasting but low-io requirements.

Maybe we introduce a "heavy" category of library access functions, and only limit
parallel requests for those.

This might also be a no-issue in reality, because realistically, how many
requests are we expecting to happen in parallel that list all items?


```
async def get_library(request: Request) -> AsyncIterator[Library]:
    """Open the Beets library exclusively for one request at a time.

    FastAPI caches the resolved value, so every handler in the request shares one
    library. The request-wide gate keeps Beets queries from overlapping across
    requests. Beets opens SQLite connections lazily; close them explicitly before
    releasing the gate.
    """
    async with request.app.state.beets_library_semaphore:
        lib = await anyio.to_thread.run_sync(
            _open_library, get_config().beets_config
        )
        try:
            yield lib
        finally:
            await anyio.to_thread.run_sync(lib._close)
```
