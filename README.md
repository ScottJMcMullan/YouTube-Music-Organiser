# ytm-organiser

> Rules-driven YAML organiser for your YouTube Music library. Idempotent,
> dry-run-first, LLM-bootstrappable.

[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Type-checked: mypy](https://img.shields.io/badge/type--checked-mypy-blue.svg)](https://mypy-lang.org/)
[![Pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://pre-commit.com)

`ytm-organiser` keeps your YouTube Music playlists in lock-step with a small
YAML file you own and edit. Drop an artist into a playlist; the next sync
pulls every track of theirs in your library into that playlist. Move them
out; the next sync removes the tracks. Anything you added manually that
doesn't match the rules gets cleaned up. **The YAML is the source of truth.**

```bash
$ ytm-organiser sync
Plan for ./rules.yaml against snapshot 2026-05-14T19:34Z
  + create playlist "Folk Metal" (PRIVATE)
  + Folk Metal: Wolf Totem — The Hu                   (artist:The Hu)
  + Folk Metal: Yuve Yuve Yu — The Hu                 (artist:The Hu)
  + Mongolian Metal: Wolf Totem — The Hu              (artist:The Hu)
  - Folk Metal: Some Live Cover                       (excluded by rule)
3 additions, 1 removal across 2 playlists. Run with --apply to commit.
```

## Why this exists

A typical YouTube Music library accretes over years: some artists you've got
the full discography, others a single album, others a single track. Sorting
that into meaningful playlists by hand is tedious, and the YouTube Music UI
gives you no good tools to keep playlists tidy as your library grows.

Existing tools didn't quite fit:

| Project                                                       | Approach                          | Why it isn't this                              |
| ------------------------------------------------------------- | --------------------------------- | ---------------------------------------------- |
| [YamlTube](https://github.com/yamltube/yamltube)              | YAML lists of video IDs           | YouTube (not Music); static lists, not rules   |
| [PlaylistWizard](https://github.com/suzuki3jp/PlaylistWizard) | JSON web app                      | Cross-platform sync, not library organisation  |
| [SyncDisBoi](https://github.com/SilentVoid13/SyncDisBoi)      | Mirror playlists between services | Reconciles two existing sources, not authoring |
| [YTPO](https://github.com/haranrk/YTPO)                       | Filesystem as state               | Folders ≈ playlists; different paradigm        |

`ytm-organiser` is **rules-driven** (artist / album / track level with
explicit precedence), **idempotent** (re-runs are no-ops when nothing
changed), and **corrective** (manual additions to managed playlists are
removed on the next sync). It only touches playlists declared in your
`rules.yaml` — anything else is left alone.

## Install

Requires Python 3.11+.

```bash
# Once published to PyPI:
uv tool install ytm-organiser
# or
pipx install ytm-organiser

# From source:
git clone https://github.com/scott-mcmullan/ytm-organiser
cd ytm-organiser
uv sync
uv run ytm-organiser --help
```

## Quickstart

```bash
# 1. Authenticate.
#    In Chrome (or any browser): open music.youtube.com signed in,
#    F12 → Network tab → reload → right-click any music.youtube.com
#    request → Copy → Copy as cURL (bash). Then:
pbpaste | ytm-organiser auth login --force        # macOS
# or run interactively and paste:
ytm-organiser auth login

# 2. Scan your library
ytm-organiser library refresh

# 3. Ask Claude to draft a starter rules.yaml from the scan
ytm-organiser init

# 4. Review the proposal in $EDITOR, then accept it
ytm-organiser init --accept <timestamp>

# 5. See what would change, then apply
ytm-organiser sync           # dry-run by default
ytm-organiser sync --apply   # commit to YouTube Music
```

**After the first run**, whenever you add new music in the YouTube
Music UI:

```bash
ytm-organiser sync --refresh           # re-scan library, dry-run sync
ytm-organiser sync --refresh --apply   # commit
```

`--refresh` rescans the library before planning. Existing rules sweep
the new tracks into matching playlists automatically. See
[docs/cookbook.md → Adding new music to your library](docs/cookbook.md#adding-new-music-to-your-library)
for ongoing-use workflows, including scheduled syncs and what to do
when new music doesn't fit any existing rule.

For OAuth instead of browser cookies (longer-lived, requires Google
Cloud setup), use `ytm-organiser auth login --oauth`. See
[docs/auth.md](docs/auth.md).

See **[docs/auth.md](docs/auth.md)** for the OAuth walkthrough and
**[docs/rules-schema.md](docs/rules-schema.md)** for the full YAML reference.

## Example `rules.yaml`

```yaml
version: 1

playlists:
  Folk Metal:
    description: "Auto-managed by ytm-organiser"
    privacy: PRIVATE
    include:
      - artist: { id: UCxxx, name: "The Hu" }
      - artist: { id: UCyyy, name: "Eluveitie" }
      - album: { id: MPREb_xxx, name: "Slania", artist: "Eluveitie" }
    exclude:
      - track: { id: vid_abc, name: "Some Live Cover" }

  Mongolian Metal:
    include:
      - artist: { id: UCxxx, name: "The Hu" }
      - artist: { id: UCzzz, name: "Tengger Cavalry" }

  Halo:
    title: "Halo OST"     # the display title overrides the key here
    include:
      - album: { id: MPREb_h1, name: "Halo 2 Vol 1" }
      - album: { id: MPREb_h2, name: "Halo 3 OST" }
      - track: { id: vid_one, name: "One Final Effort" }

  Video Game Music:
    include:
      - album: { id: MPREb_h1 }
      - album: { id: MPREb_h2 }
      - artist: { id: UCnobuo, name: "Nobuo Uematsu" }
```

The same artist or album can sit in multiple playlists — that's the whole
point. Playlist keys are also their display titles by default (set `title:`
to override). `name` fields on entries are human-readable hints; matching
is on `id` so renames on YouTube Music's side don't break your rules.

**Precedence**: track-level rules beat album-level beat artist-level.
Excludes always beat includes.

## Commands

```text
ytm-organiser auth login            Paste a 'Copy as cURL' from the Network
                                    tab (default), or pass --oauth for the
                                    device flow; --headers-file FILE supported
ytm-organiser auth status           Show which credential is active
ytm-organiser auth logout           Delete stored credentials

ytm-organiser library refresh       Re-scan and cache the library
ytm-organiser library show          Summarise the latest cached snapshot

ytm-organiser init                  Ask Claude to draft rules.yaml
ytm-organiser init --refine "..."   Iterate on the last proposal
ytm-organiser init --accept TS      Adopt a proposal to ./rules.yaml

ytm-organiser sync                  Dry-run (default): print the diff
ytm-organiser sync --apply          Commit changes to YouTube Music
ytm-organiser sync --refresh        Re-scan the library first
ytm-organiser sync --strict         Treat planner warnings as errors
ytm-organiser sync --playlist NAME  Scope to one playlist (repeatable)
```

Full command reference: **[docs/commands.md](docs/commands.md)**.

## Documentation

- **[Install](docs/install.md)** — uv, pipx, from source
- **[Auth setup](docs/auth.md)** — OAuth walkthrough with screenshots
- **[Rules schema](docs/rules-schema.md)** — every YAML field, with examples
- **[Bootstrap](docs/bootstrap.md)** — how the Claude-driven setup works
- **[Cookbook](docs/cookbook.md)** — recipes for common workflows
- **[Architecture](docs/architecture.md)** — for contributors
- **[Troubleshooting](docs/troubleshooting.md)** — common errors and fixes
- **[FAQ](docs/faq.md)**

## Contributing

Bug reports and PRs welcome. See **[CONTRIBUTING.md](CONTRIBUTING.md)** for
dev setup, test commands, and the release process.

```bash
uv sync --all-groups          # install everything
uv run pre-commit install     # set up the git hook
uv run pytest                 # run the test suite
uv run mypy ytm_organiser     # type-check
uv run mkdocs serve           # preview the docs site
```

## Disclaimer

`ytm-organiser` is **unofficial** and **unaffiliated** with Google or YouTube.
It uses the same web endpoints as the YouTube Music browser client (via
[ytmusicapi](https://github.com/sigma67/ytmusicapi)) and is subject to the
same caveats: heavy automated use may trip rate limits or other protections.
Don't blame us if your account gets a stern look from YouTube.

## Licence

MIT — see [LICENSE](LICENSE).
