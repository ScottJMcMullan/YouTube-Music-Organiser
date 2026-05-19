# Install

`ytm-organiser` requires **Python 3.11 or newer**.

## From PyPI

Once published:

```bash
uv tool install ytm-organiser
# or
pipx install ytm-organiser
```

Either gives you the `ytm-organiser` command on your `PATH` without
touching your global Python environment.

## From source

```bash
git clone https://github.com/scott-mcmullan/ytm-organiser
cd ytm-organiser
uv sync
uv run ytm-organiser --help
```

For active development:

```bash
uv sync --all-groups          # includes dev and docs dependency groups
uv run pre-commit install     # enable git hooks for ruff/mypy/codespell
uv run pytest                 # run the suite
uv run mkdocs serve           # preview these docs locally
```

## Verify

```bash
ytm-organiser --version
```

Should print something like `ytm-organiser 0.1.0`.

## Where things live

`ytm-organiser` uses platform conventions (via
[`platformdirs`](https://pypi.org/project/platformdirs/)) for cache and
config locations. On Linux it's XDG; on macOS it's `~/Library/...`; on
Windows it's `%APPDATA%` / `%LOCALAPPDATA%`.

| What | Linux | macOS |
| ---- | ----- | ----- |
| Browser auth (default) | `~/.config/ytm-organiser/browser.json` | `~/Library/Application Support/ytm-organiser/browser.json` |
| OAuth token (`--oauth`) | `~/.config/ytm-organiser/oauth.json` | `~/Library/Application Support/ytm-organiser/oauth.json` |
| Library cache (SQLite) | `~/.cache/ytm-organiser/library.db` | `~/Library/Caches/ytm-organiser/library.db` |
| LLM proposals | `~/.cache/ytm-organiser/proposals/` | `~/Library/Caches/ytm-organiser/proposals/` |
| Sync checkpoints | `~/.cache/ytm-organiser/inflight/` | `~/Library/Caches/ytm-organiser/inflight/` |
| Your rules file | `./rules.yaml` | `./rules.yaml` |

Resolve the actual paths on your machine with:

```bash
python -c "from ytm_organiser.paths import auth_token_path, cache_dir; print(auth_token_path()); print(cache_dir())"
```

Set `YTM_ORGANISER_HOME=/path` to relocate both directories under a single
root — handy for portable installs and test sandboxes.

## Uninstall

```bash
uv tool uninstall ytm-organiser   # if installed via uv tool
# or
pipx uninstall ytm-organiser

# Optional: wipe local state. Linux:
rm -rf ~/.cache/ytm-organiser ~/.config/ytm-organiser
# macOS:
rm -rf "~/Library/Caches/ytm-organiser" "~/Library/Application Support/ytm-organiser"
```
