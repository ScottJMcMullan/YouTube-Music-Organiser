# Contributing

Thanks for considering a contribution. This project is small but aims to
hold itself to the bar of a well-cared-for open-source tool.

## Setting up a dev environment

```bash
git clone https://github.com/scott-mcmullan/ytm-organiser
cd ytm-organiser
uv sync --all-groups
uv run pre-commit install
```

The dev group includes `pytest`, `mypy`, `ruff`, `pre-commit`,
`codespell`, `mdformat`, and `yamllint`. The docs group includes
`mkdocs-material` and friends.

## Day-to-day commands

```bash
uv run pytest                    # full test suite
uv run pytest tests/unit         # just the unit tests
uv run mypy ytm_organiser        # type-check (strict)
uv run ruff check ytm_organiser tests
uv run ruff format ytm_organiser tests
uv run pre-commit run --all-files
uv run mkdocs serve              # docs preview at http://127.0.0.1:8000
```

CI runs lint, type-check, tests, and a docs build on every PR. The
pre-commit hook runs the same checks locally before every commit.

## Project conventions

- **Type hints everywhere.** `mypy --strict` is the bar; new code without
  annotations will be rejected.
- **Docstrings on public API.** Google style. Module docstrings explain
  the module's role; class and function docstrings explain _why_ the thing
  exists and what its contract is.
- **No "what" comments.** Code says what; comments only when the _why_ is
  non-obvious.
- **Keep the planner pure.** No I/O, no clock reads, no globals. See
  [docs/architecture.md](docs/architecture.md).
- **Tests first for planner work.** It's where bugs hurt most and tests
  pay back forever.

## Branches and PRs

- Branch off `main`. Name it descriptively (`fix/playlist-cap-message`,
  `feat/album-glob-rules`).
- Keep PRs focused. One refactor + one feature in the same PR is two PRs
  in a trenchcoat.
- Update [CHANGELOG.md](CHANGELOG.md) under `[Unreleased]` for any
  user-visible change.
- The PR template checks: tests added or updated, changelog entry, docs
  updated. Tick what applies, explain what doesn't.

## Release process

1. Land the changes you want released on `main`.
2. Update `CHANGELOG.md`: move `[Unreleased]` items under a new version
   heading with today's date.
3. Bump the version in `pyproject.toml`.
4. Tag: `git tag -s vX.Y.Z -m "vX.Y.Z"`.
5. Push the tag. CI builds the wheel and (eventually) publishes to PyPI.

Semantic versioning. Bump:

- **Major** for breaking schema changes (`version: 2`) or CLI flag removal.
- **Minor** for new commands, new flags, new schema fields.
- **Patch** for fixes and internal improvements.

## Security

Found a vulnerability? See [SECURITY.md](SECURITY.md) — please don't open
a public issue first.

## Code of conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).
