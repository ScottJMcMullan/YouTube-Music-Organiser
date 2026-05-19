"""``ytm-organiser init`` sub-commands.

Wraps the LLM bootstrap workflow: generate a draft :file:`rules.yaml` from a
library scan, refine it via further prompts, and accept it once happy.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

app = typer.Typer(invoke_without_command=True, help="Bootstrap rules.yaml using Claude.")
console = Console()


@app.callback(invoke_without_command=True)
def init(
    ctx: typer.Context,
    refine: str | None = typer.Option(
        None,
        "--refine",
        help=(
            "Iterate on the last proposal with this instruction (e.g. 'make folk metal stricter')."
        ),
    ),
    accept: str | None = typer.Option(
        None,
        "--accept",
        help="Adopt a specific proposal timestamp into ./rules.yaml.",
    ),
    out: Path = typer.Option(  # noqa: B008 - typer pattern
        Path("rules.yaml"),
        "--out",
        "-o",
        help="Destination path when accepting a proposal.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Skip the cost-estimate confirmation prompt.",
    ),
) -> None:
    """Generate, refine, or accept a Claude-drafted rules.yaml.

    With no flags: scans the library and asks Claude for a starter rules.yaml.
    With ``--refine``: continues the conversation from the last proposal.
    With ``--accept <timestamp>``: copies the chosen proposal to ``--out``.
    """
    if ctx.invoked_subcommand is not None:
        return

    from ytm_organiser.bootstrap import run_bootstrap
    from ytm_organiser.bootstrap.review import accept_proposal

    if accept is not None:
        path = accept_proposal(timestamp=accept, destination=out)
        console.print(f"[green]✓[/green] Adopted proposal -> {path}")
        return

    result = run_bootstrap(refine=refine, skip_confirmation=yes)
    console.print(f"[green]✓[/green] Proposal written to {result.proposal_path}")
    console.print(f"  Review with: $EDITOR {result.proposal_path}")
    console.print(f"  Adopt with:  ytm-organiser init --accept {result.timestamp}")


@app.command("list")
def list_proposals() -> None:
    """List all cached proposals from previous bootstrap runs."""
    from ytm_organiser.bootstrap.review import list_proposals as _list

    proposals = _list()
    if not proposals:
        console.print("[yellow]No proposals cached yet.[/yellow]")
        return
    for p in proposals:
        console.print(f"  {p.timestamp}  ({p.summary})")


__all__ = ["app"]
