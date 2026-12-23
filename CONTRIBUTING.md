# Contributing

Thanks for helping. This guide gets you from clone to green tests in a couple of minutes.

## Setup

You need [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Andres-GP/sancocho && cd sancocho
uv sync
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
uv run pytest
```

## Everyday commands

| Command | What it does |
|---|---|
| `uv run pytest` | Unit tests with coverage (must stay above 90%) |
| `uv run pytest -m live` | Smoke tests against the real APIs |
| `uv run ruff check . && uv run ruff format .` | Lint and format |
| `uv run mypy` | Strict type check |
| `uv run --group docs mkdocs serve` | Docs at localhost:8000 |

## Branches (Git Flow)

| Branch | Purpose |
|---|---|
| `main` | Released code. Every merge is a release tagged `vX.Y.Z`. |
| `develop` | Integration branch. Open your pull requests here. |
| `feature/<short-name>` | New work, branched from `develop`. |
| `release/<version>` | Release preparation, merged into `main` and back into `develop`. |
| `hotfix/<short-name>` | Urgent fixes from `main`, merged into `main` and `develop`. |

## Commits

We use [Conventional Commits](https://www.conventionalcommits.org/), checked by a pre-commit hook:

```
feat(banrep): add TRM daily series
fix(supersociedades): accept "sept" as a month label
docs: explain period kinds
```

## Adding a data source

1. Add a module under `src/sancocho/` with Pydantic models for its records.
2. Parse defensively: unknown formats raise `SourceError`, never return a guess.
3. Mock the HTTP layer with `respx` in unit tests, and add one `@pytest.mark.live` smoke test.
4. Document it in `docs/` and in the table in the README.
