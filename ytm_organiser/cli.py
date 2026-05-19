"""Typer-based CLI surface for ytm-organiser.

This module is intentionally thin: it parses arguments and wires up calls to
the other modules. All real logic lives in :mod:`ytm_organiser.planner`,
:mod:`ytm_organiser.executor`, :mod:`ytm_organiser.library`, and friends.

Run ``ytm-organiser --help`` after installation to see the full command tree.
"""

from __future__ import annotations

import typer

from ytm_organiser import __version__

app = typer.Typer(
    name="ytm-organiser",
    help="Organise your YouTube Music library into playlists with a YAML rules file.",
    no_args_is_help=True,
    add_completion=True,
    rich_markup_mode="rich",
)


def _version_callback(value: bool) -> None:
    """Print the package version and exit."""
    if value:
        typer.echo(f"ytm-organiser {__version__}")
        raise typer.Exit


@app.callback()
def main(
    _version: bool = typer.Option(
        None,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the installed version and exit.",
    ),
) -> None:
    """ytm-organiser entry point."""


# Subcommands are registered by the modules that own them, below. Importing
# here triggers registration via the @app.command decorator on those modules.
# Keeping registration centralised avoids accidental circular imports.
from ytm_organiser import _commands  # noqa: E402, F401 - registered for side effects

__all__ = ["app"]
