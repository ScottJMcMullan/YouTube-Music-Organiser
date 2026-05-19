"""Directory resolution for cache, config, and state.

Wraps :mod:`platformdirs` so the rest of the codebase doesn't need to know
about XDG conventions. All paths returned from this module are guaranteed to
exist on disk by the time the caller receives them.

On Linux and macOS the layout is roughly:

* ``~/.cache/ytm-organiser/`` — library snapshots (SQLite), in-flight
  checkpoints, proposal drafts.
* ``~/.config/ytm-organiser/`` — OAuth tokens. Never check this directory
  into version control.

A ``YTM_ORGANISER_HOME`` environment variable, if set, overrides both
locations to a single root (useful for tests and for keeping everything
self-contained on portable installs).
"""

from __future__ import annotations

import contextlib
import os
from functools import cache
from pathlib import Path

import platformdirs

_APP_NAME = "ytm-organiser"
_ENV_OVERRIDE = "YTM_ORGANISER_HOME"


def _override_root() -> Path | None:
    """Return the override root if ``YTM_ORGANISER_HOME`` is set, else ``None``."""
    raw = os.environ.get(_ENV_OVERRIDE)
    if raw:
        return Path(raw).expanduser().resolve()
    return None


@cache
def cache_dir() -> Path:
    """Return the directory where library snapshots and proposals are stored.

    Creates the directory if it does not already exist.
    """
    override = _override_root()
    base = override / "cache" if override else Path(platformdirs.user_cache_dir(_APP_NAME))
    base.mkdir(parents=True, exist_ok=True)
    return base


@cache
def config_dir() -> Path:
    """Return the directory where OAuth tokens are stored.

    Creates the directory with restrictive permissions (``0o700``) if it does
    not already exist. The restrictive mode is best-effort — on some
    filesystems (notably FAT) the permission bits are silently ignored.
    """
    override = _override_root()
    base = override / "config" if override else Path(platformdirs.user_config_dir(_APP_NAME))
    base.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):  # pragma: no cover - filesystem-dependent
        base.chmod(0o700)
    return base


def library_db_path() -> Path:
    """Return the path to the SQLite library cache."""
    return cache_dir() / "library.db"


def inflight_dir() -> Path:
    """Return the directory for in-flight sync checkpoints.

    Created on demand; each sync run writes a single ``<run-id>.json`` file
    here and deletes it on clean completion. Leftover files signal a crashed
    run that the next ``sync`` invocation will resume.
    """
    path = cache_dir() / "inflight"
    path.mkdir(parents=True, exist_ok=True)
    return path


def proposals_dir() -> Path:
    """Return the directory where Claude-drafted ``rules.yaml`` proposals live."""
    path = cache_dir() / "proposals"
    path.mkdir(parents=True, exist_ok=True)
    return path


def lock_path() -> Path:
    """Return the path of the per-cache file lock.

    Acquired by every command that reads or writes the cache, to prevent two
    concurrent invocations from corrupting each other's state.
    """
    return cache_dir() / ".lock"


def auth_token_path() -> Path:
    """Return the canonical OAuth token file path.

    The file itself is created by :mod:`ytm_organiser.auth`; this function
    only resolves where it should live.
    """
    return config_dir() / "oauth.json"


def browser_token_path() -> Path:
    """Return the canonical browser-headers token file path.

    Pasted-from-browser auth (the default for ``auth login``) lands here.
    Format is the JSON dict produced by
    :func:`ytmusicapi.auth.browser.setup_browser` — request headers keyed
    by name, including ``cookie`` and ``x-goog-authuser``.
    """
    return config_dir() / "browser.json"
