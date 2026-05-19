# Architecture

Audience: contributors. End users probably want the
[rules schema reference](rules-schema.md) or [command reference](commands.md).

## Guiding principle

**The planner is pure.** Everything that talks to YouTube Music, the
filesystem, or the clock lives at the edges; everything that _decides_
what should happen takes typed inputs and returns typed outputs with no
I/O. This keeps decision logic exhaustively unit-testable without going
near the network.

```mermaid
flowchart TD
    rules[("rules.yaml")]
    loader["rules.loader<br/>(ruamel)"]
    ytm1(("YouTube<br/>Music"))
    client["ytm_client"]
    library["library"]
    cache[("cache<br/>SQLite")]
    planner{{"planner.plan<br/>(pure)"}}
    render["render<br/>(dry-run)"]
    executor["executor<br/>(apply)"]
    ytm2(("YouTube<br/>Music"))
    warnings["warnings"]

    rules --> loader
    loader -- RulesFile --> planner
    ytm1 --> client
    client --> library
    library --> cache
    cache -- LibrarySnapshot --> planner
    planner -- SyncPlan --> render
    planner -- SyncPlan --> executor
    planner --> warnings
    executor --> ytm2

    classDef pure fill:#e3f2fd,stroke:#1565c0,stroke-width:2px;
    classDef io fill:#fff3e0,stroke:#e65100;
    classDef store fill:#f3e5f5,stroke:#6a1b9a;
    class planner pure;
    class client,library,executor io;
    class rules,cache store;
```

## Module breakdown

| Module                           | Role                                                         |
| -------------------------------- | ------------------------------------------------------------ |
| `paths`                          | XDG-style cache/config directory resolution.                 |
| `errors`                         | Exception hierarchy; every error has a stable exit code.     |
| `models`                         | Pydantic models for library and remote state (immutable).    |
| `rules.schema`                   | Pydantic models for `rules.yaml` — single source of truth.   |
| `rules.loader`                   | ruamel-backed parse + validation.                            |
| `cache`                          | SQLite snapshot store; file lock; GC.                        |
| `auth`                           | OAuth device flow; token I/O.                                |
| `ytm_client`                     | Only module that imports `ytmusicapi`; retries; typed shims. |
| `library`                        | Refresh the cache from YTM.                                  |
| `planner`                        | Pure decision logic.                                         |
| `executor`                       | Apply a `SyncPlan` to YTM; batched; resumable.               |
| `runner`                         | Orchestrator (`sync` command's brain).                       |
| `render`                         | Rich rendering of `SyncPlan` for dry-run output.             |
| `bootstrap`                      | LLM-driven first-time setup.                                 |
| `cli`, `_commands`, `commands.*` | Typer plumbing.                                              |

## Where to look first

| Reading goal                           | Start with                                                                                                                                             |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| "How does precedence work?"            | [planner.py](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/planner.py): `_track_passes_excludes` and the comments around it. |
| "What's the YAML shape?"               | [rules/schema.py](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/rules/schema.py).                                            |
| "How does the cache work?"             | [cache.py](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/cache.py); SQL DDL is in `_SCHEMA_DDL`.                             |
| "How does apply not blow up half-way?" | [executor.py](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/executor.py): checkpoint writes around `_execute_playlist`.      |
| "What does Claude see?"                | [bootstrap/prompt.py](https://github.com/scott-mcmullan/ytm-organiser/blob/main/ytm_organiser/bootstrap/prompt.py).                                    |

## Testing strategy

- **Unit tests** are pure. `tests/unit/test_planner.py` covers the
  precedence matrix exhaustively; `tests/unit/test_rules_schema.py` covers
  every validator path. These run in a couple of seconds and pay back
  forever.
- **Integration tests** in `tests/integration/test_executor.py` exercise
  the executor end-to-end with a `FakeYTMClient` that records calls. No
  network, but the full control flow.
- **No real-network tests in CI.** Anything that actually talks to YTM
  belongs in a manual smoke script — we don't want CI to depend on the
  user's library or an external service.

## Constraints worth knowing

- **No real-network call may be in a test that runs by default.** The
  `pytest` marker `@pytest.mark.integration` is reserved for tests that
  use fakes — if you ever add one that hits the network, mark it
  separately and deselect by default.
- **The planner must stay pure.** No `datetime.now()` inside, no file
  reads, no logging that varies with environment. Tests pass `now` and
  `rules_hash` explicitly for a reason.
- **Type hints are mandatory on public APIs**, checked by `mypy --strict`
  in CI.
- **Docstrings are mandatory on public APIs** (enforced by ruff's `D`
  ruleset). Private helpers get a one-line docstring at most.

## Adding a new feature

1. Decide whether it's a _decision_ (goes in planner / rules) or an
   _action_ (goes in executor / client).
2. Add a model first (`models.py` or `rules/schema.py`). Make the validator
   reject mistakes loudly.
3. Add a planner branch. Write the tests _first_.
4. If it talks to YTM, add a thin method on `YTMClient`.
5. Wire it into the executor or library scanner.
6. Update the dry-run renderer if it needs a new shape.
7. Update [rules-schema.md](rules-schema.md) and [commands.md](commands.md).
8. Add a CHANGELOG entry.

## Anti-patterns

- **Stuffing more logic into `cli.py`.** That module wires; it doesn't
  decide. New flag → new method in `runner` or `executor`; not new logic
  in the command function.
- **Reaching across the planner boundary.** The planner only sees what's
  passed to it. Don't add a global, don't import `library.py` from inside
  it. If you need new data, add it to the input models.
- **Tests that mock the planner.** If you're tempted, you're probably
  asserting on intermediate state — refactor the production code so the
  output you want is part of the `SyncPlan` and assert on that.
