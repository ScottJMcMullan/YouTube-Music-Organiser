"""``ytm-organiser sync`` sub-command.

Dry-run by default. ``--apply`` writes through to YouTube Music.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

app = typer.Typer(invoke_without_command=True, help="Reconcile YouTube Music with rules.yaml.")
console = Console()


@app.callback(invoke_without_command=True)
def sync(
    rules_file: Path = typer.Option(  # noqa: B008 - typer pattern
        Path("rules.yaml"),
        "--rules",
        "-r",
        help="Path to the rules file. Defaults to ./rules.yaml.",
        exists=False,  # we validate ourselves with a friendlier error
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Actually write changes. Without this flag, sync is a dry-run.",
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Re-scan the YouTube Music library before planning.",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Treat planner warnings (stale IDs, empty matches) as errors.",
    ),
    playlist: list[str] = typer.Option(  # noqa: B008 - typer pattern
        [],
        "--playlist",
        "-p",
        help="Limit sync to the named playlists (repeatable). Defaults to all.",
    ),
) -> None:
    """Compute and (optionally) apply the diff between rules.yaml and YTM."""
    from ytm_organiser.runner import run_sync

    exit_code = run_sync(
        rules_path=rules_file,
        apply=apply,
        refresh=refresh,
        strict=strict,
        scope=tuple(playlist) or None,
        console=console,
    )
    raise typer.Exit(code=exit_code)


__all__ = ["app"]
