"""Command registration module.

Imported by :mod:`ytm_organiser.cli` for its side effects. Each sub-app is
defined in its own focused module under :mod:`ytm_organiser.commands` and
attached here so the top-level CLI stays a flat list of mounts.
"""

from __future__ import annotations

from ytm_organiser.cli import app
from ytm_organiser.commands import auth_cmd, init_cmd, library_cmd, sync_cmd

app.add_typer(auth_cmd.app, name="auth", help="Authenticate with YouTube Music.")
app.add_typer(library_cmd.app, name="library", help="Inspect and refresh the local library cache.")
app.add_typer(init_cmd.app, name="init", help="Bootstrap a starter rules.yaml using Claude.")
app.add_typer(sync_cmd.app, name="sync", help="Reconcile YouTube Music with rules.yaml.")
