# Contributing

We are always happy to see new contributors! Whether small or large, every contribution is welcome. Please follow these guidelines to ensure a smooth contribution process.

## Getting started

In the following we assume you have general knowledge of git and are familiar with the command line.

Clone the repo:

```bash
git clone https://github.com/metasauce/beets-flask
cd beets-flask
```

## Development Setup

### Using nix

For a reproducible development environment on Linux and macOS, use [Nix](https://nixos.org/) (optionally with [direnv](https://direnv.net/)):

```bash
nix develop  # or: direnv allow
```

This provides the development toolchain for checks and tests. Docker is still required to run the app via the dev container workflow.

### Manual setup

We highly recommend using Nix, but it can be overkill for one-time contributions. If you prefer to set up the development environment manually, install the following dependencies: [Docker](https://docs.docker.com/get-started/) + [Docker Compose](https://docs.docker.com/compose/), [git](https://git-scm.com/downloads), [Python 3.12](https://www.python.org/downloads/), [uv](https://docs.astral.sh/uv/), [Node.js 22](https://nodejs.org/en/download/), [pnpm 12.9.0](https://pnpm.io/installation), and [go-task](https://taskfile.dev/), then install the dependencies:

```bash
uv sync --directory backend --locked --all-extras --dev
pnpm --dir frontend install --frozen-lockfile
```

On macOS, install the frontend packages inside the container ([see here](resources/macos)).

## Running beets-flask in dev mode

Dev mode runs the app with the development configuration: the backend runs with debug/reload enabled and the frontend is served by the Vite dev server instead of a production build. Changes to Python files reload the backend automatically, and changes to TypeScript/React files are hot-reloaded by Vite in the browser.

### Using Docker

```bash
mkdir -p local/music local/config local/logs
cp docker/docker-compose.dev.yaml docker/docker-compose.dev-local.yaml
docker compose -f docker/docker-compose.dev-local.yaml up --build
```

The app runs at `localhost:5001` and Vite at `localhost:5173`. Edit `docker-compose.dev-local.yaml` if your user/group IDs or mount paths differ.

### Without Docker (bare metal)

Not documented yet. We may make running the app without Docker easier in the future.

## Code quality

We use [go-task](https://taskfile.dev/) to manage common/recurring tasks. Run

```bash
task --list
```

for a list of all current commands, including `task check`, `task format`, and `task tests` (with `:backend` / `:frontend` suffixes where available). File-oriented tasks accept optional paths after `--`, for example `task lint:backend -- backend/beets_flask/utility.py`, and default to the full backend/frontend when no paths are given.

### Pre-commit hooks

We use pre-commit to run formatting and lint checks automatically before each commit. The hooks call go-task tasks, so go-task must be available (provided by Nix/direnv or the manual setup above). Install the hooks once with:

```bash
uv run --project backend pre-commit install
```

The hooks pass the staged files to the go-task tasks, so ruff, mypy, eslint, and prettier only run on staged files and fix lint/format issues where possible. Frontend type checking (`tsc`) runs as part of `task check:frontend` and CI, since TypeScript checks the whole project rather than individual files.

## Pull Requests

Fork the repository, create a branch, and open a PR with a clear description. See [this guide](https://docs.github.com/en/get-started/quickstart/contributing-to-projects) if needed.
