# Claude guidance for this repo

ytm-organiser: a Python CLI that organises a YouTube Music library into
managed playlists driven by a YAML rules file. Dry-run-first, idempotent,
LLM-bootstrappable.

## Workflow

All commands run via uv:

```
uv run pytest                              # tests (70+ live in tests/)
uv run ruff check ytm_organiser tests
uv run ruff format ytm_organiser tests
uv run mypy ytm_organiser                  # strict; must pass on every change
uv run mkdocs build --strict               # docs site; --strict in CI
uv run pre-commit run --all-files
```

CI runs the same set, plus tests on 3.11/3.12/3.13 across Linux and macOS.

## Architectural invariants (load-bearing)

- **The planner is pure.** [`ytm_organiser/planner.py`](ytm_organiser/planner.py)
  takes `(RulesFile, LibrarySnapshot, RemotePlaylistState, rules_hash, now)`
  and returns a `SyncPlan`. No I/O, no clock reads, no globals, no
  randomness. If you're tempted to add `datetime.now()` or to import
  `library.py` from inside the planner, don't — refactor so the input is
  passed in.
- **`ytm_client.py` is the only module that imports `ytmusicapi`.** Every
  other module talks to a typed `YTMClient` so unit tests don't need the
  network. Don't sprinkle `import ytmusicapi` elsewhere. The one allowed
  exception is `auth.py`, which lazily imports `ytmusicapi.auth.*` to
  delegate the device/browser flows.
- **Two auth methods, browser-default.** `auth login` paths through
  `run_browser_login` (paste headers from DevTools); `--oauth` flips to
  the device flow. The client picks whichever credential file is on
  disk via `detect_active_credentials`; if both, the more recently
  modified wins. Files are `browser.json` and `oauth.json` in the
  config dir.
- **Match by ID, never by title.** `video_id` / `browse_id` are the only
  identity. Display fields like `title`, `artist_name` are hints for human
  readers and dry-run output.
- **The rules schema is authoritative.** [`ytm_organiser/rules/schema.py`](ytm_organiser/rules/schema.py)
  is the single source of truth for valid `rules.yaml`. Update the schema
  first, then the planner, then [docs/rules-schema.md](docs/rules-schema.md).
- **Precedence**: track > album > artist; excludes beat includes at the
  same or lower level. Tests in [`tests/unit/test_planner.py`](tests/unit/test_planner.py)
  cover every cell of the matrix — add a new test there for any precedence
  change.
- **Sync is dry-run by default.** `--apply` is the only flag that mutates
  YTM. Don't add code paths that mutate without going through the planner
  → executor pipeline.

## Where to look first

| Reading goal | Start with |
| ------------ | ---------- |
| Precedence semantics | `planner.py` → `_track_passes_excludes` |
| YAML shape | `rules/schema.py` |
| Cache shape | `cache.py` → `_SCHEMA_DDL` |
| Resume after a crashed apply | `executor.py` → `_execute_playlist` |
| What Claude sees in `init` | `bootstrap/prompt.py` |

Full module map: [docs/architecture.md](docs/architecture.md).

## Style and conventions

- **Type hints on every public function.** Enforced by `mypy --strict`.
- **Google-style docstrings on public APIs.** Module docstrings explain
  the module's role in the architecture. Private helpers get a one-line
  docstring at most.
- **No "what" comments.** Code says what; comments only when the *why* is
  non-obvious (a subtle invariant, a workaround for a YTM quirk, a
  precedence edge case).
- **Playlist keys are human-readable.** Up to 100 chars, no ASCII control
  characters; spaces, capitals and Unicode all allowed. The key doubles as
  the display title — `title:` is optional and defaults to the key. Use
  `rules.effective_title(key)` rather than `rule.title` to get the
  resolved title.
- **Mermaid for diagrams.** mkdocs is configured with
  `pymdownx.superfences` custom fences. See `docs/architecture.md` and
  `docs/bootstrap.md`.

## Sandbox gotchas in this repo

When working from Claude Code's default sandbox:

- **`ytmusicapi` will not import.** Its `auth/oauth/credentials.py` matches
  the `**/credentials*` deny rule, so any subprocess that imports
  `ytmusicapi` fails with `ModuleNotFoundError`. Run static checks
  (`mypy`, `ruff`) and pure unit tests freely; ask the user to run
  anything that actually hits YTM outside the sandbox.
- **`~/.cache/uv` is not writable.** Ask the user to run `uv sync`
  themselves; don't try to install dependencies from inside the sandbox.
- **`.git` is not writable.** `git init`, `git add`, `git commit` must be
  run by the user. Stage and message can still be drafted here.

## Testing strategy

- Unit tests are pure and live in [`tests/unit/`](tests/unit). They build
  fixtures inline with helpers from [`tests/builders.py`](tests/builders.py).
  Run in well under a second.
- Integration tests in [`tests/integration/`](tests/integration) use a
  `FakeYTMClient` to exercise full control flow without the network.
- **No tests should hit the real YouTube Music API by default.** If you
  add one that does, mark it `@pytest.mark.integration` and deselect it
  in the default `pytest` invocation.
- `tests/conftest.py` sets `YTM_ORGANISER_HOME=<tmp>` for every test so
  the suite never touches the user's real cache or config directory.

## Common pitfalls

- **Adding a flag to `cli.py`.** Wire it into [`runner.py`](ytm_organiser/runner.py)
  or [`executor.py`](ytm_organiser/executor.py); the CLI module is plumbing.
- **Reaching across the planner boundary.** Don't import `library.py`,
  `cache.py`, or `ytm_client.py` from `planner.py`. If you need new
  information, add a field to the input models in [`models.py`](ytm_organiser/models.py).
- **Mocking the planner in tests.** If you're tempted, you're probably
  asserting on intermediate state. Add the missing fact to `SyncPlan` and
  assert on the output instead.
- **Forgetting the CHANGELOG.** Any user-visible change needs an entry
  under `[Unreleased]` in [CHANGELOG.md](CHANGELOG.md).

## Don't

- Don't commit `rules.yaml` from the developer's own library — it's
  gitignored.
- Don't commit `oauth.json` or anything matching `*credentials*`,
  `*.token`, or `.env*`.
- Don't bypass `mypy --strict` with broad `# type: ignore`. Tighten the
  type or fix the underlying issue.
- Don't bypass `ruff check` with broad `# noqa`. Use a per-line code
  (`# noqa: PLC0415`) and explain *why* in the trailing comment.

## Disclaimer

`ytm-organiser` is unofficial and unaffiliated with Google or YouTube.
Treat OAuth credentials and tokens as secrets. See [SECURITY.md](SECURITY.md).
