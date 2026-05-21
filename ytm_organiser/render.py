"""Rich rendering for :class:`~ytm_organiser.planner.SyncPlan` output.

Splitting rendering out of the planner keeps the planner pure (so its tests
stay fast) and keeps presentation decisions in one obvious place. Every
function here takes a :class:`SyncPlan` and a :class:`rich.console.Console`
and returns ``None`` — anything fancier (HTML, JSON, CI logs) would mean a
new function in this module, not a change to the planner.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ytm_organiser.planner import PlaylistPlan, SyncPlan, TrackAddition, TrackRemoval

if TYPE_CHECKING:
    from rich.console import Console

    from ytm_organiser.audit import AuditReport
    from ytm_organiser.library import LibraryDiff

__all__ = [
    "render_audit_report",
    "render_library_diff",
    "render_plan",
    "render_plan_compact",
]

_REMOVAL_STYLES: dict[str, str] = {
    "not_in_rules": "red",
    "excluded": "yellow",
    "no_longer_in_library": "magenta",
}


def render_plan(plan: SyncPlan, console: Console, *, show_noop: bool = False) -> None:
    """Render the full plan with one section per playlist."""
    if not plan.has_changes and not show_noop:
        console.print(
            "[green]Nothing to do.[/green] Every managed playlist already matches rules.yaml."
        )
        _print_warnings(plan, console)
        return

    header = Text.assemble(
        ("ytm-organiser sync plan\n", "bold"),
        (f"  snapshot:    {plan.library_snapshot_id}\n", "dim"),
        (f"  rules hash:  {plan.rules_file_hash}\n", "dim"),
        (f"  generated:   {plan.generated_at.isoformat(timespec='seconds')}", "dim"),
    )
    console.print(Panel(header, border_style="cyan", expand=False))

    for playlist_plan in plan.playlists:
        if playlist_plan.action == "noop" and not show_noop:
            continue
        console.print(_render_playlist(playlist_plan))

    summary = (
        f"[bold]Summary:[/bold] "
        f"{plan.total_additions} addition(s), "
        f"{plan.total_removals} removal(s) across "
        f"{sum(1 for p in plan.playlists if p.action != 'noop')} playlist(s)."
    )
    console.print(summary)
    _print_warnings(plan, console)


def render_plan_compact(plan: SyncPlan, console: Console) -> None:
    """Render a single-line summary; useful for CI logs."""
    console.print(
        f"{plan.total_additions} add, {plan.total_removals} remove, {len(plan.warnings)} warning(s)"
    )


def _render_playlist(playlist_plan: PlaylistPlan) -> Panel:
    """Return a Rich :class:`Panel` describing one playlist's actions."""
    action_styles = {"create": "green", "update": "cyan", "noop": "dim"}
    title = Text.assemble(
        (f"{playlist_plan.action.upper():>6}  ", action_styles[playlist_plan.action]),
        (f"{playlist_plan.key}  ", "bold"),
        (f'"{playlist_plan.title}"', "italic"),
        (f"  ({playlist_plan.final_track_count} track(s) after sync)", "dim"),
    )

    children: list[Group | Table | Text] = []

    if playlist_plan.additions:
        children.append(_additions_table(playlist_plan.additions))
    if playlist_plan.removals:
        children.append(_removals_table(playlist_plan.removals))
    if not playlist_plan.additions and not playlist_plan.removals:
        children.append(Text("  (no changes)", style="dim"))

    return Panel(Group(*children), title=title, border_style="cyan", title_align="left")


def _additions_table(additions: tuple[TrackAddition, ...]) -> Table:
    """Format additions as a table with a column of matching rules."""
    table = Table(show_header=True, header_style="bold green", expand=True)
    table.add_column("+", width=2, style="green")
    table.add_column("Track")
    table.add_column("Artist")
    table.add_column("Reason")
    for addition in additions:
        reasons = ", ".join(f"{r.rule_kind}:{r.rule_display}" for r in addition.reasons)
        table.add_row(
            "+",
            addition.track.title,
            addition.track.artist or "—",
            reasons,
        )
    return table


def _removals_table(removals: tuple[TrackRemoval, ...]) -> Table:
    """Format removals with a colour-coded reason column."""
    table = Table(show_header=True, header_style="bold red", expand=True)
    table.add_column("−", width=2, style="red")
    table.add_column("Track")
    table.add_column("Artist")
    table.add_column("Reason")
    for removal in removals:
        style = _REMOVAL_STYLES.get(removal.reason, "white")
        table.add_row(
            "−",
            removal.track.title,
            removal.track.artist or "—",
            Text(removal.reason, style=style),
        )
    return table


def _print_warnings(plan: SyncPlan, console: Console) -> None:
    """Print any planner warnings as a yellow block; no-op when empty."""
    if not plan.warnings:
        return
    body = Text("\n".join(f"• {w.message}" for w in plan.warnings))
    console.print(Panel(body, title=f"{len(plan.warnings)} warning(s)", border_style="yellow"))


# ---------------------------------------------------------------------------
# Audit report
# ---------------------------------------------------------------------------


def render_audit_report(
    report: AuditReport,
    console: Console,
    *,
    limit: int = 10,
    show_all: bool = False,
) -> None:
    """Print a coverage audit (orphan entities + stale rules).

    Args:
        report: The audit report.
        console: Rich console.
        limit: Max items per list. Ignored when ``show_all`` is ``True``.
        show_all: Show every orphan instead of just the top ``limit``.
    """
    summary = Table.grid(padding=(0, 2))
    summary.add_column(justify="left")
    summary.add_column(justify="right")
    summary.add_column(justify="right")
    summary.add_row(
        "[bold]Tracks[/bold]",
        f"{report.covered_tracks} / {report.total_tracks}",
        f"({report.coverage_track_pct:.1f}%)",
    )
    summary.add_row(
        "[bold]Artists[/bold]",
        f"{report.covered_artists} / {report.total_artists}",
        f"({report.coverage_artist_pct:.1f}%)",
    )
    summary.add_row(
        "[bold]Albums[/bold]",
        f"{report.covered_albums} / {report.total_albums}",
        f"({report.coverage_album_pct:.1f}%)",
    )
    console.print(
        Panel(
            summary,
            title=f"Coverage of snapshot {report.snapshot_id}",
            border_style="cyan",
            expand=False,
        )
    )

    _render_orphan_entities(
        console,
        title="Orphan artists",
        items=report.orphan_artists,
        limit=limit,
        show_all=show_all,
        flag_name="--show-all",
    )
    _render_orphan_entities(
        console,
        title="Orphan albums",
        items=report.orphan_albums,
        limit=limit,
        show_all=show_all,
        flag_name="--show-all",
    )

    if report.orphan_tracks:
        count = len(report.orphan_tracks)
        items = report.orphan_tracks if show_all else report.orphan_tracks[:limit]
        table = Table(
            title=f"Orphan tracks ({count} total)",
            show_header=True,
            header_style="bold yellow",
        )
        table.add_column("Title")
        table.add_column("Artist")
        table.add_column("Album")
        table.add_column("Video ID", style="dim")
        for track in items:
            table.add_row(track.title, track.artist or "—", track.album or "—", track.video_id)
        console.print(table)
        if not show_all and count > limit:
            console.print(
                f"  [dim]... {count - limit} more orphan track(s). "
                "Pass --show-all to see them.[/dim]"
            )

    if report.stale_rules:
        body = Text("\n".join(f"• {w.message}" for w in report.stale_rules))
        console.print(
            Panel(
                body,
                title=f"Stale rule references ({len(report.stale_rules)})",
                border_style="yellow",
            )
        )

    if not (
        report.orphan_artists or report.orphan_albums or report.orphan_tracks or report.stale_rules
    ):
        console.print(
            "[green]✓ Every library entity is claimed by at least one rule, "
            "and every rule references a known entity.[/green]"
        )


def _render_orphan_entities(
    console: Console,
    *,
    title: str,
    items: tuple[Any, ...],
    limit: int,
    show_all: bool,
    flag_name: str,
) -> None:
    """Render an orphan-entity table (artists or albums) with a head/tail summary."""
    if not items:
        return
    count = len(items)
    rendered = items if show_all else items[:limit]
    table = Table(title=f"{title} ({count} total)", show_header=True, header_style="bold yellow")
    table.add_column("Name")
    table.add_column("Library tracks", justify="right")
    table.add_column("Browse ID", style="dim")
    for entity in rendered:
        table.add_row(entity.name, str(entity.library_tracks), entity.entity_id)
    console.print(table)
    if not show_all and count > limit:
        console.print(f"  [dim]... {count - limit} more. Pass {flag_name} to see them.[/dim]")


# ---------------------------------------------------------------------------
# Library diff (cached vs live scan)
# ---------------------------------------------------------------------------


def render_library_diff(
    diff: LibraryDiff,
    console: Console,
    *,
    limit: int = 20,
    show_all: bool = False,
) -> None:
    """Print added/removed entities between a cached snapshot and a fresh scan."""
    if not diff.has_changes:
        console.print(
            "[green]✓ No changes since the last `library refresh`.[/green] "
            "Your cache is up to date."
        )
        return

    summary = Table.grid(padding=(0, 2))
    summary.add_column(justify="left")
    summary.add_column(justify="right", style="green")
    summary.add_column(justify="right", style="red")
    summary.add_row("[bold]Type[/bold]", "[bold]added[/bold]", "[bold]removed[/bold]")
    summary.add_row("Artists", f"+{len(diff.added_artists)}", f"-{len(diff.removed_artists)}")
    summary.add_row("Albums", f"+{len(diff.added_albums)}", f"-{len(diff.removed_albums)}")
    summary.add_row("Tracks", f"+{len(diff.added_tracks)}", f"-{len(diff.removed_tracks)}")
    console.print(
        Panel(summary, title="Library diff (cache vs live)", border_style="cyan", expand=False)
    )

    _render_diff_section(
        console, "Added artists", diff.added_artists, "+", "green", limit, show_all
    )
    _render_diff_section(
        console, "Removed artists", diff.removed_artists, "−", "red", limit, show_all
    )
    _render_diff_section(console, "Added albums", diff.added_albums, "+", "green", limit, show_all)
    _render_diff_section(
        console, "Removed albums", diff.removed_albums, "−", "red", limit, show_all
    )
    _render_diff_tracks(console, "Added tracks", diff.added_tracks, "+", "green", limit, show_all)
    _render_diff_tracks(console, "Removed tracks", diff.removed_tracks, "−", "red", limit, show_all)

    console.print(
        "[dim]Run `ytm-organiser library refresh` to write this diff into the cache.[/dim]"
    )


def _render_diff_section(
    console: Console,
    title: str,
    items: tuple[Any, ...],
    glyph: str,
    style: str,
    limit: int,
    show_all: bool,
) -> None:
    """Render added/removed artists or albums."""
    if not items:
        return
    rendered = items if show_all else items[:limit]
    table = Table(title=f"{title} ({len(items)})", show_header=True)
    table.add_column(glyph, width=2, style=style)
    table.add_column("Name")
    table.add_column("Browse ID", style="dim")
    for entity in rendered:
        table.add_row(glyph, entity.name, entity.browse_id)
    console.print(table)
    if not show_all and len(items) > limit:
        console.print(f"  [dim]... {len(items) - limit} more. Pass --show-all to see them.[/dim]")


def _render_diff_tracks(
    console: Console,
    title: str,
    items: tuple[Any, ...],
    glyph: str,
    style: str,
    limit: int,
    show_all: bool,
) -> None:
    """Render added/removed tracks."""
    if not items:
        return
    rendered = items if show_all else items[:limit]
    table = Table(title=f"{title} ({len(items)})", show_header=True)
    table.add_column(glyph, width=2, style=style)
    table.add_column("Title")
    table.add_column("Artist")
    table.add_column("Album")
    for track in rendered:
        table.add_row(glyph, track.title, track.artist_name or "—", track.album_name or "—")
    console.print(table)
    if not show_all and len(items) > limit:
        console.print(f"  [dim]... {len(items) - limit} more. Pass --show-all to see them.[/dim]")
