"""``ytm-organiser library`` sub-commands."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(no_args_is_help=True, help="Inspect and refresh the local library cache.")
console = Console()


@app.command("refresh")
def refresh() -> None:
    """Re-scan the YouTube Music library and write a fresh cache snapshot."""
    from ytm_organiser.library import refresh_library

    snapshot = refresh_library()
    console.print(
        f"[green]✓[/green] Snapshot {snapshot.id} written:"
        f" {len(snapshot.artists)} artists, {len(snapshot.albums)} albums,"
        f" {len(snapshot.tracks)} tracks."
    )


@app.command("export")
def export(
    json_only: bool = typer.Option(
        False,
        "--json",
        help="Emit only the library JSON, without the system prompt or instruction stub.",
    ),
) -> None:
    """Print a Claude-ready bootstrap prompt to stdout.

    Use this when you can't or don't want to set ``$ANTHROPIC_API_KEY`` (for
    example, when your Claude access is managed by your organisation and the
    API key isn't available). The output of this command can be pasted into
    Claude.ai, Claude Code, or any other LLM chat interface. Save the YAML
    Claude returns as ``./rules.yaml``.

    Pass ``--json`` to skip the system prompt and instruction stub and emit
    only the library data — useful when you're already chatting in a session
    that has the system prompt loaded another way.
    """
    from ytm_organiser.bootstrap import (
        LIBRARY_SECTION_HEADER,
        SYSTEM_PROMPT,
        serialise_library,
        user_instruction_section,
    )
    from ytm_organiser.library import load_latest_snapshot

    snapshot = load_latest_snapshot()
    if snapshot is None:
        console.print(
            "[yellow]No snapshot cached yet.[/yellow] Run `ytm-organiser library refresh`."
        )
        raise typer.Exit(code=1)

    library_json = serialise_library(snapshot)

    if json_only:
        typer.echo(library_json)
        return

    typer.echo("=== SYSTEM PROMPT ===\n")
    typer.echo(SYSTEM_PROMPT)
    typer.echo("\n=== USER MESSAGE ===\n")
    typer.echo(LIBRARY_SECTION_HEADER)
    typer.echo("\n```json")
    typer.echo(library_json)
    typer.echo("```\n")
    typer.echo(user_instruction_section(None))


@app.command("show")
def show() -> None:
    """Summarise the most recent cached snapshot."""
    from ytm_organiser.library import load_latest_snapshot

    snapshot = load_latest_snapshot()
    if snapshot is None:
        console.print(
            "[yellow]No snapshot cached yet.[/yellow] Run `ytm-organiser library refresh`."
        )
        raise typer.Exit(code=1)

    table = Table(title=f"Snapshot {snapshot.id}", show_header=True, header_style="bold")
    table.add_column("Entity")
    table.add_column("Count", justify="right")
    table.add_row("Artists", str(len(snapshot.artists)))
    table.add_row("Albums", str(len(snapshot.albums)))
    table.add_row("Tracks", str(len(snapshot.tracks)))
    console.print(table)


__all__ = ["app"]
