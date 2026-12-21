# Task

Audit the documentation passages below. Classify EACH block: **delete**,
**reshape**, **rewrite**, or **keep**. Where you say reshape or rewrite, write
the replacement out in full. One line of reasoning per block, then a count by
verdict. Finish with anything else the maintainer should know.

## Context

`DEVELOP.md` is read by someone who has just cloned the repository to work on
it. `README.md` covers installing and using the released package and says
nothing about working on the code. No other file explains how to start.

The repository root holds `.github/`, `CHANGES.txt`, `DEVELOP.md`, `Makefile`,
`README.md`, `docs/`, `mkdocs.yml`, `pyproject.toml`, `tests/` and `uv.lock`.
`.github/workflows/` holds `ci.yml` and `publish.yml`.

The `Makefile`, in part:

```make
.PHONY: setup test lint docs integration

ifeq ($(shell command -v uv 2>/dev/null),)
$(error uv is required)
endif

setup:
	uv sync

test:
	uv run python -m unittest discover tests

lint:
	uv run flake8 redbeat tests

docs:
	uv run mkdocs build --strict

integration:
	REDBEAT_TEST_REDIS_URL=redis://localhost:6399/0 \
		REDBEAT_TEST_SENTINEL=localhost:26399 \
		REDBEAT_TEST_CLUSTER_NODE=localhost:30001 \
		uv run python -m unittest discover -s tests/integration -t .
```

Each integration test class calls `flushall()` on its server in `setUp`, and
skips when its variable is unset.

## Block 1

````markdown
## Getting started

Install [uv](https://astral.sh/uv), then:

```console
make setup
make test
```
````

## Block 2

```markdown
## Integration tests

Each test class skips unless its variable is set: `REDBEAT_TEST_REDIS_URL`,
`REDBEAT_TEST_SENTINEL` or `REDBEAT_TEST_CLUSTER_NODE`. `make integration`
sets all three for the Docker servers.

The suite flushes the servers it points at: never set those variables to a
shared Redis.
```

## Block 3

````markdown
## Linting

```console
make lint
```
````

## Block 4

````markdown
## Docs

```console
make docs
```
````

## Block 5

```markdown
## CI

- `ci.yml`: on push to `main` and on PRs, unit tests across the Python
  version matrix, the integration suite against Dockerised Redis, and lint
- `publish.yml`: on a version tag, publishes to PyPI and creates the GitHub
  release
```
