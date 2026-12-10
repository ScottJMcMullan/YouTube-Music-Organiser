"""OAuth credential management for the YouTube Music API.

Wraps :mod:`ytmusicapi.auth.oauth` so the rest of the codebase deals only in
:class:`TokenInfo`. The OAuth flow used here is Google's *limited input
device flow* — the same one a smart TV uses. The user provides a
``client_id`` and ``client_secret`` from a Google Cloud Console TV/Limited
Input application, then enters a short verification code at a URL displayed
in their terminal.

Credentials are stored as JSON at :func:`ytm_organiser.paths.auth_token_path`
with ``0o600`` permissions. They are *secrets* — never commit them, never
log them, never include them in bug reports.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from rich.console import Console
from rich.panel import Panel

from ytm_organiser.errors import AuthError
from ytm_organiser.paths import auth_token_path, browser_token_path

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ytmusicapi.auth.oauth.credentials import OAuthCredentials

__all__ = [
    "AuthMethod",
    "TokenInfo",
    "build_oauth_client",
    "delete_token",
    "describe_token",
    "detect_active_credentials",
    "load_token_payload",
    "run_browser_login",
    "run_oauth_login",
]


AuthMethod = Literal["browser", "oauth"]
"""How a stored credential was obtained.

* ``"browser"`` — cookies pasted from a browser (default; easiest).
* ``"oauth"``   — Google limited-input device flow.
"""

_CLIENT_ID_ENV = "YTM_ORGANISER_OAUTH_CLIENT_ID"
_CLIENT_SECRET_ENV = "YTM_ORGANISER_OAUTH_CLIENT_SECRET"  # noqa: S105 - env var name, not a value


@dataclass(frozen=True, kw_only=True)
class TokenInfo:
    """Human-readable summary of a stored credential.

    Attributes:
        method: Which auth method created this credential.
        path: Where the credential JSON lives on disk.
        account_label: Identifier we display when summarising auth state.
            Best-effort — neither method exposes the user's email.
        issued_at: When the credential was written (file mtime).
        expires_at: When the access token expires. ``None`` for browser
            files (the cookie is valid as long as the browser session is)
            and OAuth files without an `expires_in` field.
    """

    method: AuthMethod
    path: Path
    account_label: str
    issued_at: datetime
    expires_at: datetime | None


def _load_credentials_from_env() -> tuple[str, str]:
    """Return ``(client_id, client_secret)`` from environment variables.

    Raises:
        AuthError: If either variable is missing or empty. The error message
            includes the exact variable names and a pointer to the auth
            documentation.
    """
    client_id = os.environ.get(_CLIENT_ID_ENV, "").strip()
    client_secret = os.environ.get(_CLIENT_SECRET_ENV, "").strip()
    if not client_id or not client_secret:
        msg = (
            f"OAuth credentials not configured. Set ${_CLIENT_ID_ENV} and "
            f"${_CLIENT_SECRET_ENV} to the values from your Google Cloud Console "
            "TV/Limited Input application. See docs/auth.md for the walkthrough."
        )
        raise AuthError(msg)
    return client_id, client_secret


def _oauth_credentials() -> OAuthCredentials:
    """Construct an :class:`OAuthCredentials` instance from the environment."""
    # Imported lazily so the rest of the package stays importable in
    # environments where ytmusicapi can't be loaded (e.g. sandboxed CI).
    from ytmusicapi.auth.oauth import OAuthCredentials  # noqa: PLC0415

    client_id, client_secret = _load_credentials_from_env()
    return OAuthCredentials(client_id=client_id, client_secret=client_secret)


def run_oauth_login(*, force: bool = False, console: Console | None = None) -> Path:
    """Run Google's limited-input device flow and save the resulting token.

    Args:
        force: If ``True``, overwrite an existing token. If ``False`` (the
            default) and a token already exists, raises :class:`AuthError`
            so the user has to opt in to clobbering it.
        console: Optional :class:`rich.console.Console` for output; a new
            one is created if not provided.

    Returns:
        The path the token was written to.

    Raises:
        AuthError: If credentials aren't configured, the device flow times
            out, or writing the token fails.
    """
    console = console or Console()
    target = auth_token_path()
    if target.exists() and not force:
        msg = (
            f"refusing to overwrite existing token at {target}. "
            "Pass --force to re-run the OAuth flow."
        )
        raise AuthError(msg)

    creds = _oauth_credentials()
    try:
        code = creds.get_code()
    except Exception as exc:  # pragma: no cover - depends on network
        msg = f"failed to start OAuth device flow: {exc}"
        raise AuthError(msg) from exc

    verification_url = code.get("verification_url") or "https://www.google.com/device"
    user_code = code["user_code"]

    console.print(
        Panel.fit(
            f"[bold]Open[/bold] {verification_url}\n"
            f"[bold]Enter code[/bold] [yellow]{user_code}[/yellow]\n\n"
            "Sign in, approve access, then come back here.",
            title="YouTube Music OAuth",
            border_style="cyan",
        )
    )

    # Google's device endpoint returns ``{"error": "authorization_pending"}``
    # until the user finishes the flow. We can't poll in a loop without
    # spamming Google, so block on stdin and only call token_from_code once
    # the user confirms they're done.
    console.input("[dim]Press Enter once you've approved access...[/dim] ")

    try:
        token_dict = creds.token_from_code(code["device_code"])
    except Exception as exc:  # pragma: no cover - depends on network
        msg = f"OAuth flow did not complete: {exc}"
        raise AuthError(msg) from exc

    if "error" in token_dict:
        # Google returned a structured error rather than a token. Surface its
        # description directly so the user can act on it.
        error_code = token_dict.get("error", "unknown")
        description = token_dict.get("error_description", "")
        msg = (
            f"OAuth flow did not complete: {error_code}"
            f"{' — ' + str(description) if description else ''}. "
            "Re-run `ytm-organiser auth login --force` and approve access "
            "before pressing Enter."
        )
        raise AuthError(msg)

    if "access_token" not in token_dict:
        # Defensive: any response without an access_token is unusable, even
        # if Google didn't flag it as an error.
        msg = (
            "OAuth response was missing an access token. Re-run "
            "`ytm-organiser auth login --force` and try again."
        )
        raise AuthError(msg)

    _write_token(target, token_dict)
    return target


def run_browser_login(
    *,
    force: bool = False,
    console: Console | None = None,
    headers_file: Path | None = None,
) -> Path:
    """Capture browser-cookie auth from pasted request headers.

    The user opens YouTube Music in a logged-in browser, opens DevTools,
    finds any authenticated request to ``music.youtube.com``, copies the
    request headers (Chrome: right-click → *Copy* → *Copy as cURL*), and
    pastes them here. We delegate parsing to
    :func:`ytmusicapi.auth.browser.setup_browser`, which extracts the
    cookie + auth headers and writes the file in the format
    ``YTMusic("browser.json")`` expects.

    Args:
        force: If ``True``, overwrite an existing browser-auth file.
            Otherwise raises :class:`AuthError` when one already exists.
        console: Optional :class:`rich.console.Console` for output.
        headers_file: Optional path to a file containing the headers
            block or cURL command. When supplied, ytm-organiser reads
            the file instead of prompting. Useful for big pastes that
            misbehave in your terminal, or for scripted use.

    Returns:
        The path the credential was written to.

    Raises:
        AuthError: If credentials are already present (without ``--force``),
            the input is unparsable, or required headers (``cookie``,
            ``x-goog-authuser``) are missing.
    """
    console = console or Console()
    target = browser_token_path()
    if target.exists() and not force:
        msg = (
            f"refusing to overwrite existing browser credentials at {target}. "
            "Pass --force to capture fresh headers."
        )
        raise AuthError(msg)

    if headers_file is not None:
        try:
            raw_input_text = headers_file.read_text(encoding="utf-8")
        except OSError as exc:
            msg = f"could not read --headers-file {headers_file}: {exc}"
            raise AuthError(msg) from exc
    elif not sys.stdin.isatty():
        # Piped input (e.g. `pbpaste | ytm-organiser auth login`) — skip
        # the interactive panel and read whatever's on stdin.
        raw_input_text = sys.stdin.read()
    else:
        console.print(
            Panel.fit(
                "1. Open [cyan]music.youtube.com[/cyan] in a logged-in "
                "browser tab.\n"
                "2. Open DevTools ([bold]F12[/bold]) → [bold]Network[/bold] "
                "tab. Reload if empty.\n"
                "3. Click any request to [cyan]music.youtube.com[/cyan] "
                "(e.g. a [cyan]/youtubei/v1/browse[/cyan] POST).\n"
                "4. Right-click it → [bold]Copy[/bold] → "
                "[bold]Copy as cURL (bash)[/bold].\n"
                "5. Paste below; finish with [bold]Ctrl-D[/bold] "
                "(macOS/Linux) or [bold]Ctrl-Z, Enter[/bold] (Windows).\n\n"
                "[dim]Big paste hanging the terminal? Either pipe the "
                "clipboard:\n"
                "  [bold]pbpaste | ytm-organiser auth login --force[/bold] "
                "(macOS)\n"
                "or save to a file and pass it:\n"
                "  [bold]ytm-organiser auth login --force --headers-file "
                "FILE[/bold].[/dim]",
                title="YouTube Music browser auth",
                border_style="cyan",
            )
        )
        raw_input_text = _read_paste_until_eof()

    if not raw_input_text.strip():
        msg = "no input received — paste headers (or a cURL command) before EOF."
        raise AuthError(msg)

    headers_text = _normalise_paste(raw_input_text)

    # Lazy import: keeps the module importable in environments where
    # ytmusicapi can't be loaded.
    from ytmusicapi.auth.browser import setup_browser  # noqa: PLC0415
    from ytmusicapi.exceptions import YTMusicError, YTMusicUserError  # noqa: PLC0415

    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        setup_browser(filepath=str(target), headers_raw=headers_text)
    except YTMusicUserError as exc:
        msg = (
            f"{exc}\n\nIf you pasted just a cookie string, make sure it's the "
            "actual `document.cookie` output (looks like "
            "'NAME1=value1; NAME2=value2; ...'). If you pasted headers, make "
            "sure the request you copied was to music.youtube.com and you "
            "were logged in when it ran."
        )
        raise AuthError(msg) from exc
    except YTMusicError as exc:
        msg = f"failed to parse pasted input: {exc}"
        raise AuthError(msg) from exc

    _ensure_browser_authorization(target)

    with contextlib.suppress(OSError):  # pragma: no cover - filesystem-dependent
        target.chmod(0o600)
    return target


def _ensure_browser_authorization(file_path: Path) -> None:
    """Patch in an ``authorization`` header so ytmusicapi flags the file as browser auth.

    ytmusicapi's auth-type detection
    (``ytmusicapi.auth.auth_parse.determine_auth_type``) treats a file as
    BROWSER only when its ``authorization`` header contains the literal
    string ``"SAPISIDHASH"``. Pasted ``document.cookie`` output never
    contains that header — the browser computes it per-request — so we
    have to synthesise one. The value is regenerated on every API call
    (``ytmusic.py:177``), making our placeholder a pure type-detection
    marker rather than a real credential.
    """
    from ytmusicapi.helpers import (  # noqa: PLC0415
        get_authorization,
        sapisid_from_cookie,
    )

    headers = json.loads(file_path.read_text(encoding="utf-8"))
    existing = headers.get("authorization") or headers.get("Authorization") or ""
    if "SAPISIDHASH" in str(existing):
        return

    cookie = headers.get("cookie") or headers.get("Cookie") or ""
    if not cookie:
        msg = "saved browser auth file is missing a cookie header."
        raise AuthError(msg)

    try:
        sapisid = sapisid_from_cookie(cookie)
    except KeyError as exc:
        msg = (
            "the pasted cookie does not contain a `__Secure-3PAPISID` value, "
            "which ytmusicapi needs to authenticate. Make sure you copied the "
            "cookie from https://music.youtube.com while logged in (not from "
            "incognito mode, and not from plain youtube.com)."
        )
        raise AuthError(msg) from exc

    headers["authorization"] = get_authorization(sapisid + " https://music.youtube.com")
    file_path.write_text(
        json.dumps(headers, indent=4, sort_keys=True),
        encoding="utf-8",
    )


def _read_paste_until_eof() -> str:
    """Read lines from stdin until EOF, returning them joined by newlines."""
    lines: list[str] = []
    while True:
        try:
            lines.append(input())
        except EOFError:
            break
    return "\n".join(lines)


def _normalise_paste(raw: str) -> str:
    r"""Return a `Key: Value\n…` block suitable for :func:`setup_browser`.

    Accepts three shapes:

    * A **Chrome "Copy as cURL" command** — ``-H`` / ``--header`` and
      ``-b`` / ``--cookie`` flags are extracted as header lines.
    * **Raw request headers** (multiple lines of ``Key: Value``) — passed
      through unchanged.
    * A **bare cookie string** (the output of ``document.cookie``) —
      wrapped with a ``cookie:`` header and a default ``x-goog-authuser: 0``.
      Note: usually insufficient on its own because HttpOnly cookies are
      missing from ``document.cookie``; kept as a fallback for unusual
      setups.

    Detection runs in that order: cURL first (cheapest signal), then
    headers (presence of a ``cookie:`` line), else cookie-only.
    """
    curl_output = _curl_to_headers(raw)
    if curl_output is not None:
        return curl_output

    has_cookie_header = any(
        line.lstrip().lower().startswith("cookie:") for line in raw.splitlines() if line.strip()
    )
    if has_cookie_header:
        return raw
    # Treat as cookie-only. Flatten to a single line, strip a trailing
    # semicolon and the wrapping quotes that some Chrome console outputs add.
    cookie = " ".join(line.strip() for line in raw.splitlines() if line.strip()).strip()
    cookie = cookie.strip("'\"").rstrip(";").strip()
    if not cookie:
        msg = "input was empty after trimming."
        raise AuthError(msg)
    return f"cookie: {cookie}\nx-goog-authuser: 0"


_CURL_HEADER_RE = re.compile(r"(?:-H|--header)\s+(['\"])(.+?)\1", re.DOTALL)
_CURL_COOKIE_RE = re.compile(r"(?:-b|--cookie)\s+(['\"])(.+?)\1", re.DOTALL)


def _curl_to_headers(raw: str) -> str | None:
    """Extract `Key: Value` lines from a Chrome 'Copy as cURL' command.

    Returns ``None`` if the input doesn't start with ``curl``. Handles
    backslash-continued lines and either single or double quoting around
    the header value. Cookies passed via ``-b``/``--cookie`` are promoted
    to a ``cookie:`` header line if one isn't already present.
    """
    stripped = raw.lstrip()
    if not stripped.startswith("curl "):
        return None

    # Collapse shell line continuations.
    joined = re.sub(r"\\\r?\n", " ", raw)

    headers = [match.group(2) for match in _CURL_HEADER_RE.finditer(joined)]
    if not any(h.lower().startswith("cookie:") for h in headers):
        cookie_match = _CURL_COOKIE_RE.search(joined)
        if cookie_match is not None:
            headers.append(f"cookie: {cookie_match.group(2)}")

    if not headers:
        return None
    return "\n".join(headers)


def _write_token(path: Path, payload: Mapping[str, object]) -> None:
    """Write the token JSON with restrictive permissions.

    The payload is saved verbatim so that ytmusicapi's ``RefreshingToken``
    can construct itself from the file via ``cls(**raw_token)``. Don't add
    fields here — anything not in :class:`ytmusicapi.auth.oauth.token.Token`'s
    annotations will raise ``TypeError`` on the next read.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    with contextlib.suppress(OSError):  # pragma: no cover - filesystem-dependent
        path.chmod(0o600)


def load_token_payload(path: Path | None = None) -> dict[str, object] | None:
    """Return the parsed token JSON, or ``None`` if no token is on disk."""
    target = path or auth_token_path()
    if not target.exists():
        return None
    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"token file at {target} is unreadable or corrupt: {exc}"
        raise AuthError(msg) from exc
    if not isinstance(parsed, dict):
        msg = f"token file at {target} did not contain a JSON object"
        raise AuthError(msg)
    return parsed


def detect_active_credentials() -> tuple[AuthMethod, Path] | None:
    """Return the auth method and path of the active credential, or ``None``.

    Prefers browser auth over OAuth when both files exist; if both, the
    more recently modified one wins. The caller treats the return value
    as opaque — :class:`ytm_organiser.ytm_client.YTMClient` uses it to
    decide how to construct the underlying ``YTMusic`` instance.
    """
    browser = browser_token_path()
    oauth = auth_token_path()
    browser_exists = browser.exists()
    oauth_exists = oauth.exists()
    if browser_exists and oauth_exists:
        if browser.stat().st_mtime >= oauth.stat().st_mtime:
            return "browser", browser
        return "oauth", oauth
    if browser_exists:
        return "browser", browser
    if oauth_exists:
        return "oauth", oauth
    return None


def describe_token(path: Path | None = None) -> TokenInfo | None:
    """Return a :class:`TokenInfo` for the stored credential, or ``None`` if absent.

    Without ``path``, finds whichever credential is active via
    :func:`detect_active_credentials`. With a path, infers the method
    from the filename (the path resolvers in :mod:`ytm_organiser.paths`
    are the only callers that produce these names).
    """
    if path is not None:
        method = _method_for_path(path)
        target = path
    else:
        active = detect_active_credentials()
        if active is None:
            return None
        method, target = active

    payload = load_token_payload(target)
    if payload is None:
        return None

    # File mtime stands in for "issued at" — neither file shape stores
    # this directly.
    issued_at = datetime.fromtimestamp(target.stat().st_mtime).astimezone()

    expires_at: datetime | None = None
    if method == "oauth":
        expires_in = payload.get("expires_in")
        if isinstance(expires_in, int | float):
            expires_at = datetime.fromtimestamp(
                issued_at.timestamp() + float(expires_in)
            ).astimezone()

    return TokenInfo(
        method=method,
        path=target,
        account_label=_derive_account_label(method, payload),
        issued_at=issued_at,
        expires_at=expires_at,
    )


def _method_for_path(path: Path) -> AuthMethod:
    """Map a known credential filename to its :data:`AuthMethod`."""
    if path == browser_token_path():
        return "browser"
    return "oauth"


def _derive_account_label(method: AuthMethod, payload: dict[str, object]) -> str:
    """Pick a human-readable label for the authenticated account.

    Neither auth method returns the user's email. Best we can do is hash
    a stable substring of the credential so the user can distinguish
    between accounts in their `auth status` output.
    """
    if method == "browser":
        cookie = payload.get("cookie") or payload.get("Cookie") or ""
        if isinstance(cookie, str) and cookie:
            return f"YTM account (cookie prefix {cookie[:8]}…)"
    token = payload.get("access_token")
    if isinstance(token, str) and token:
        return f"YTM account (token prefix {token[:8]}…)"
    return "YTM account"


def delete_token(path: Path | None = None) -> bool:
    """Delete stored credentials. Returns ``True`` if any file was deleted.

    Without ``path``, deletes both browser and OAuth files if present —
    `auth logout` is "wipe my auth", not "wipe one method". With a path,
    deletes only that file.
    """
    if path is not None:
        if not path.exists():
            return False
        path.unlink()
        return True
    deleted = False
    for candidate in (browser_token_path(), auth_token_path()):
        if candidate.exists():
            candidate.unlink()
            deleted = True
    return deleted


def build_oauth_client() -> OAuthCredentials:
    """Return the OAuthCredentials needed by :mod:`ytmusicapi`.

    Exposed for :mod:`ytm_organiser.ytm_client` which instantiates the
    YTMusic client. Kept here so the credential-loading logic is in one
    place.
    """
    return _oauth_credentials()
