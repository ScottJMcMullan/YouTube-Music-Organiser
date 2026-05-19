"""``ytm-organiser auth`` sub-commands."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

app = typer.Typer(no_args_is_help=True, help="Manage YouTube Music authentication.")
console = Console()


@app.command("login")
def login(
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Overwrite existing credentials and re-run the flow.",
    ),
    oauth: bool = typer.Option(
        False,
        "--oauth",
        help=(
            "Use Google's OAuth device flow instead of pasted browser "
            "cookies. Requires $YTM_ORGANISER_OAUTH_CLIENT_ID and "
            "$YTM_ORGANISER_OAUTH_CLIENT_SECRET. See docs/auth.md."
        ),
    ),
    headers_file: Path | None = typer.Option(  # noqa: B008 - typer pattern
        None,
        "--headers-file",
        help=(
            "Read browser headers (or a cURL command) from this file "
            "instead of stdin. Useful when pasting a long cURL command "
            "into the terminal is unreliable."
        ),
        exists=False,
    ),
) -> None:
    """Capture credentials for YouTube Music.

    Defaults to **browser auth**: paste request headers from a logged-in
    YouTube Music tab. No Google Cloud setup required, but the cookie
    expires periodically and must be re-pasted (run ``auth login --force``).

    Pass ``--oauth`` to use Google's limited-input device flow instead.
    OAuth credentials don't expire, but require a Google Cloud project,
    OAuth client of type "TVs and Limited Input devices", and the
    target Google account on the project's test-users list.
    """
    if oauth:
        from ytm_organiser.auth import run_oauth_login

        if headers_file is not None:
            raise typer.BadParameter("--headers-file is only valid with browser auth, not --oauth.")
        path = run_oauth_login(force=force, console=console)
        method = "OAuth"
    else:
        from ytm_organiser.auth import run_browser_login

        path = run_browser_login(force=force, console=console, headers_file=headers_file)
        method = "browser"
    console.print(f"[green]✓[/green] {method} credentials stored at: {path}")


@app.command("status")
def status() -> None:
    """Show whether credentials are on disk and which account they belong to."""
    from ytm_organiser.auth import describe_token

    info = describe_token()
    if info is None:
        console.print("[yellow]No credentials on disk.[/yellow] Run `ytm-organiser auth login`.")
        raise typer.Exit(code=1)
    console.print(f"[green]Authenticated[/green] as {info.account_label}")
    console.print(f"  Method:      {info.method}")
    console.print(f"  Path:        {info.path}")
    console.print(f"  Issued:      {info.issued_at}")
    if info.method == "browser":
        # Browser cookies don't carry expiry — they're valid as long as
        # the source browser session is.
        console.print("  Expires:     n/a (re-paste when API calls start 401-ing)")
    else:
        console.print(f"  Expires:     {info.expires_at or 'never (refresh-capable)'}")


@app.command("logout")
def logout() -> None:
    """Delete stored credentials (both browser and OAuth, if present)."""
    from ytm_organiser.auth import delete_token

    deleted = delete_token()
    if deleted:
        console.print("[green]✓[/green] Credentials deleted.")
    else:
        console.print("[yellow]No credentials to delete.[/yellow]")


__all__ = ["app"]
