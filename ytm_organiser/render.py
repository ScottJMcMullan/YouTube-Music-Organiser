"""Rich rendering for :class:`~ytm_organiser.planner.SyncPlan` output.

Splitting rendering out of the planner keeps the planner pure (so its tests
stay fast) and keeps presentation decisions in one obvious place. Every
function here takes a :class:`SyncPlan` and a :class:`rich.console.Console`
and returns ``None`` — anything fancier (HTML, JSON, CI logs) would mean a
new function in this module, not a change to the planner.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ytm_organiser.planner import PlaylistPlan, SyncPlan, TrackAddition, TrackRemoval

if TYPE_CHECKING:
    from rich.console import Console

__all__ = ["render_plan", "render_plan_compact"]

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
