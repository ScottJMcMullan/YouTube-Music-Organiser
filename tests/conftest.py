"""Pytest configuration shared across the suite.

The single fixture here points :mod:`ytm_organiser.paths` at a per-test
temporary directory by setting ``YTM_ORGANISER_HOME`` before any code looks
at the environment. This ensures no test ever touches the developer's real
cache or config directory, regardless of platform or sandbox.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_app_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ``YTM_ORGANISER_HOME`` at ``tmp_path`` for the duration of the test.

    Also clears the :func:`functools.cache` on the path resolvers so the
    override takes effect even if a previous test already populated the cache.
    """
    home = tmp_path / "ytm-organiser-home"
    home.mkdir()
    monkeypatch.setenv("YTM_ORGANISER_HOME", str(home))

    from ytm_organiser import paths  # noqa: PLC0415 - import after env mutation

    paths.cache_dir.cache_clear()
    paths.config_dir.cache_clear()
    return home
