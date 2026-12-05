# Benchmark specification: Quart-to-FastAPI migration

## Goal

Build and run a repeatable, local benchmark that answers two questions:

1. Did the FastAPI migration make any important request paths meaningfully faster?
2. Did it introduce a meaningful latency, throughput, resource-use, or concurrency regression elsewhere?

Compare the pre-migration revision with the post-migration revision using the same machine, data, workload, server settings, and measurement procedure. This is a measurement task, not a production optimization task: do not tune either revision during the comparison.

## Comparison revisions

- **Baseline:** the last commit before the Quart-to-FastAPI migration (identify and record the exact SHA; likely the merge base of `main` and `feat/fastapi`).
- **Candidate:** the exact FastAPI revision being evaluated. Record its SHA. If review fixes have landed, include them in the candidate and state that explicitly.
- Install each revision from its own lockfile in an isolated worktree/environment. Do not copy one revision's dependencies into the other.
- Use the same Python minor version, OS, CPU power mode, server command, Uvicorn worker count, environment variables, and external services for both. Run revisions sequentially, not concurrently.

If the pre-migration revision cannot be run without unrelated environmental changes, stop and document the blocker rather than silently comparing unlike setups.

## Workload

Use a deterministic, local Beets library fixture large enough to exercise realistic queries (at least several thousand tracks, hundreds of albums, and varied artists/genres). Generate or reuse the same fixture for both revisions; record its size and generation procedure. Do not use live MusicBrainz, Discogs, or other remote services.

Benchmark the same externally visible URLs on both revisions. First confirm the route and response contract exists on both. Include these representative paths where supported:

1. **Frontend delivery:** `GET /` and one built static asset (baseline and candidate must use the same build artifact).
2. **Library list/browse:** album and item list requests with a fixed query/page size; include both a first page and a later/cursor page if available.
3. **Library detail/search:** one item or album detail request and an artist/listing request.
4. **Library statistics:** `/api_v1/library/stats`, distinguishing cold filesystem-size work from warm/cached work.
5. **Artwork:** one local-library artwork response with a fixed image, if present in both revisions.
6. **Audio streaming:** one fixed audio item. Measure time to first byte and time to consume a fixed number of bytes (or the full response if the client must read it fully); do not assume HTTP range support unless both revisions expose it. Distinguish cold transcode from warm-cache behavior.
7. **Mixed concurrency:** a fixed mix of browse/detail requests while stats and one slower request are active. This detects event-loop blocking and head-of-line latency regressions that isolated requests can hide.

Do not make uploads or destructive API requests part of the default run. If upload behavior is important, test it separately against a disposable inbox and report it as a distinct scenario.

## Measurement procedure

- Use a real local Uvicorn process and HTTP client/load generator, not only an in-process test client. Bind to loopback; do not expose the benchmark server externally.
- Keep server settings identical, especially worker count and request body limit. Record the exact command and environment.
- Validate responses before measuring: expected status, response shape, and a small set of stable values. Count errors/timeouts as failures; never omit them from results.
- For each workload, run a 10-second warm-up followed by at least five measured runs of 30 seconds each. Use the same request mix, concurrency, and rate/closed-loop mode in both revisions. Include concurrency 1 and a modest concurrent level (for example 8); include a higher level only if it remains stable on the available hardware.
- Record cold and warm runs separately where caches exist. Reset only the relevant cache/data between cold runs, identically for each revision. Never compare a cold baseline with a warm candidate.
- Keep benchmark database and media on the same local storage. Keep Redis and other required services in the same state. Exclude first-time startup/migration work from steady-state HTTP measurements, but record startup time separately if it materially changed.
- Avoid unrelated CPU, disk, or network activity. Record machine model/CPU, OS, Python version, dependency lock/revision, filesystem, worker count, and benchmark tool versions.

## Metrics and analysis

For every endpoint/scenario and run, capture:

- request count, successful count, error count, and timeout count;
- latency p50, p95, and p99 (plus min/mean only as supplementary values);
- throughput (requests/second) for fixed-concurrency tests;
- time to first byte and transfer duration for streaming responses;
- process CPU and peak/steady RSS if the chosen harness can collect them reliably.

Report the median across measured runs and the per-run spread. Preserve raw machine-readable output (CSV or JSON). Compare candidate to baseline as both absolute values and percentage change. Use a 10% change in p95 latency or throughput as an initial materiality band, and require the direction to repeat in at least four of five runs; always report failures/timeouts separately. Treat smaller changes as inconclusive/no material change unless the run-to-run spread is substantially tighter. Call out noisy results rather than declaring wins. Flag any reproducible p95/p99 or throughput degradation, even if a separate endpoint improved.

## Harness and deliverables

Create a small reproducible benchmark harness in the repository-root `benchmark/` directory, with:

- a deterministic dataset/setup step;
- a command to run one revision and save raw results plus environment metadata;
- a command or documented procedure to compare baseline and candidate outputs;
- bounded request rates/timeouts and cleanup of temporary processes/data on success or failure.

The harness must not alter production code or persistent user libraries. Use disposable worktrees, database files, media, inboxes, and output directories. Document any prerequisites (for example FFmpeg or Redis), but keep optional scenarios skippable with an explicit reason.

Commit the harness separately from generated measurements. Run the harness against both revisions, then add a concise Markdown report containing exact SHAs, environment, commands, dataset, result table, raw-output paths, interpretation, and limitations. Do not commit large generated databases/media; commit only small raw results if appropriate and useful for reproducibility.

## Acceptance criteria

- A second developer can follow the documented commands to recreate the comparison without relying on live external APIs or personal data.
- Baseline and candidate use identical data and request scenarios; the exact revisions and environment are recorded.
- The report includes latency percentiles, throughput, failures, cold/warm distinctions, and the mixed-concurrency scenario.
- Results are based on repeated runs and include raw data, not only a hand-written summary.
- No production behavior is changed merely to improve benchmark scores.
- The final summary identifies meaningful wins, regressions, and inconclusive/no-change areas, and recommends follow-up only where measurements support it.

## Stop conditions

Stop and report a blocker if the baseline cannot be started, a comparable deterministic dataset cannot be built, or the two revisions cannot be run under equivalent conditions. Do not “fix” baseline-only incompatibilities as part of this benchmark task; isolate and document any necessary harness adapter instead.
