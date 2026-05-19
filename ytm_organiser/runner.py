"""Orchestrator for ``ytm-organiser sync``.

Glues together the rules loader, library cache, YTM client, planner,
renderer, and (optionally) executor. Lives one layer above the CLI command
module so it can be exercised by integration tests without going through
Typer's argument parser.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ytm_organiser.cache import with_cache_lock
from ytm_organiser.errors import (
    AuthError,
    ConfigError,
    PlanError,
    YTMOrganiserError,
)
from ytm_organiser.executor import ExecutionResult, apply_plan
from ytm_organiser.library import load_latest_snapshot, refresh_library
from ytm_organiser.models import LibrarySnapshot, RemotePlaylistState
from ytm_organiser.planner import SyncPlan, plan
from ytm_organiser.render import render_plan
from ytm_organiser.rules.loader import load_rules_file, rules_file_hash
from ytm_organiser.ytm_client import YTMClient

if TYPE_CHECKING:
    from pathlib import Path

    from rich.console import Console

    from ytm_organiser.rules.schema import RulesFile

__all__ = ["build_plan", "fetch_remote_state", "run_sync"]

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_NO_CHANGES = 0


def run_sync(
    *,
    rules_path: Path,
    apply: bool,
    refresh: bool,
    strict: bool,
    scope: tuple[str, ...] | None,
    console: Console,
    client: YTMClient | None = None,
) -> int:
    """Run the full sync flow and return a CLI exit code.

    Args:
        rules_path: Path to ``rules.yaml``.
        apply: When ``False``, perform a dry-run; when ``True``, execute the
            plan against YouTube Music.
        refresh: When ``True``, scan the library first; when ``False``, use
            the cached snapshot (failing if the cache is empty).
        strict: When ``True``, planner warnings become errors.
        scope: Optional restriction to a subset of playlist keys; ``None``
            plans for every playlist.
        console: Rich console for user-facing output.
        client: Optional YTM client; auto-constructed from the saved token
            when not supplied. Injected by tests.

    Returns:
        Exit code: ``0`` on success (changes applied or dry-run completed),
        non-zero on error. The CLI command wraps the result in ``typer.Exit``.
    """
    try:
        rules = load_rules_file(rules_path)
    except ConfigError as exc:
        console.print(f"[red]{exc}[/red]")
        return exc.exit_code

    try:
        yc = client or YTMClient.from_default_token()
    except AuthError as exc:
        console.print(f"[red]{exc}[/red]")
        return exc.exit_code

    snapshot = refresh_library(client=yc) if refresh else load_latest_snapshot()
    if snapshot is None:
        console.print(
            "[red]No library snapshot cached.[/red] "
            "Run `ytm-organiser library refresh` (or pass --refresh) first."
        )
        return EXIT_ERROR

    try:
        remote = fetch_remote_state(yc, rules)
    except YTMOrganiserError as exc:
        console.print(f"[red]{exc}[/red]")
        return exc.exit_code

    try:
        sync_plan = build_plan(
            rules=rules,
            rules_path=rules_path,
            snapshot=snapshot,
            remote=remote,
            strict=strict,
            scope=scope,
        )
    except PlanError as exc:
        console.print(f"[red]{exc}[/red]")
        return exc.exit_code

    render_plan(sync_plan, console)

    if not apply:
        if sync_plan.has_changes:
            console.print("\n[dim]Re-run with [bold]--apply[/bold] to commit these changes.[/dim]")
        return EXIT_OK

    if not sync_plan.has_changes:
        return EXIT_NO_CHANGES

    result = apply_plan(sync_plan, rules=rules, client=yc)
    _render_execution_result(result, console)
    return EXIT_OK if result.succeeded else EXIT_ERROR


def build_plan(
    *,
    rules: RulesFile,
    rules_path: Path,
    snapshot: LibrarySnapshot,
    remote: RemotePlaylistState,
    strict: bool,
    scope: tuple[str, ...] | None,
) -> SyncPlan:
    """Convenience wrapper around :func:`ytm_organiser.planner.plan`.

    Computes the rules-file hash and threads everything through, so the CLI
    and integration tests can call a single function.
    """
    return plan(
        rules,
        snapshot,
        remote,
        rules_hash=rules_file_hash(rules_path),
        scope=scope,
        strict=strict,
    )


def fetch_remote_state(client: YTMClient, rules: RulesFile) -> RemotePlaylistState:
    """Fetch the current YTM state of each managed playlist.

    Looks up every playlist by title via :meth:`YTMClient.fetch_library_playlists`.
    Playlists declared in ``rules.yaml`` but not present on YTM are left out
    of the returned state — the planner will emit ``create`` actions for them.

    Uses the cache lock for the duration so a concurrent ``library refresh``
    cannot interleave reads.
    """
    with with_cache_lock():
        index = {title: playlist_id for playlist_id, title in client.fetch_library_playlists()}
        by_key = {}
        for key in rules.playlists:
            playlist_id = index.get(rules.effective_title(key))
            if playlist_id is None:
                continue
            by_key[key] = client.fetch_playlist(playlist_id)
    return RemotePlaylistState(by_key=by_key)


def _render_execution_result(result: ExecutionResult, console: Console) -> None:
    """Print a per-playlist summary of an apply run."""
    console.print(f"\n[bold]Execution run {result.run_id}[/bold]")
    for per in result.playlists:
        status = "ok" if per.succeeded else "errors"
        style = "green" if per.succeeded else "red"
        console.print(
            f"  [{style}]{status:>6}[/{style}]  {per.key}  "
            f"+{len(per.added_video_ids)} -{len(per.removed_video_ids)}"
        )
        if per.error:
            console.print(f"           [red]{per.error}[/red]")
        for video_id, msg in per.add_failures.items():
            console.print(f"           [yellow]add failed {video_id}:[/yellow] {msg}")
        for video_id, msg in per.remove_failures.items():
            console.print(f"           [yellow]remove failed {video_id}:[/yellow] {msg}")
