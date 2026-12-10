"""Tests for the interactive login flows and token file handling in :mod:`ytm_organiser.auth`.

The flows import ytmusicapi lazily. These tests swap fakes for those leaf
modules into ``sys.modules``, so no test needs ytmusicapi or the network.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console
from ytm_organiser import auth
from ytm_organiser.auth import (
    build_oauth_client,
    delete_token,
    describe_token,
    load_token_payload,
    run_browser_login,
    run_oauth_login,
)
from ytm_organiser.errors import AuthError
from ytm_organiser.paths import auth_token_path, browser_token_path

COOKIE = "SID=abc; __Secure-3PAPISID=sapisid123"
HEADERS = f"cookie: {COOKIE}\nx-goog-authuser: 0"


def _console() -> Console:
    return Console(file=io.StringIO(), width=120)


class YTMusicError(Exception):
    pass


class YTMusicUserError(YTMusicError):
    pass


@pytest.fixture
def oauth_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake ``ytmusicapi.auth.oauth`` whose device flow returns ``state["token"]``."""
    state: dict[str, Any] = {"token": {"access_token": "ya29.new", "expires_in": 3600}}

    class _OAuthCredentials:
        def __init__(self, client_id: str, client_secret: str) -> None:
            self.client_id = client_id
            self.client_secret = client_secret

        def get_code(self) -> dict[str, str]:
            return {"user_code": "ABCD-EFGH", "device_code": "dev-1"}

        def token_from_code(self, device_code: str) -> dict[str, Any]:
            state["device_code"] = device_code
            return state["token"]

    monkeypatch.setitem(
        sys.modules, "ytmusicapi.auth.oauth", SimpleNamespace(OAuthCredentials=_OAuthCredentials)
    )
    monkeypatch.setenv("YTM_ORGANISER_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("YTM_ORGANISER_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr("builtins.input", lambda *_: "")
    return state


@pytest.fixture
def browser_env(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Fake the ytmusicapi browser-auth modules; ``state["error"]`` makes setup fail."""
    state: dict[str, Any] = {"error": None, "headers": None}

    def _setup_browser(filepath: str, headers_raw: str) -> None:
        if state["error"] is not None:
            raise state["error"]
        state["headers"] = headers_raw
        cookie = next(
            line.split(":", 1)[1].strip()
            for line in headers_raw.splitlines()
            if line.lower().startswith("cookie:")
        )
        Path(filepath).write_text(
            json.dumps({"cookie": cookie, "x-goog-authuser": "0"}), encoding="utf-8"
        )

    def _sapisid_from_cookie(cookie: str) -> str:
        parts = dict(p.strip().split("=", 1) for p in cookie.split(";") if "=" in p)
        return parts["__Secure-3PAPISID"]

    modules = {
        "ytmusicapi.auth.browser": SimpleNamespace(setup_browser=_setup_browser),
        "ytmusicapi.exceptions": SimpleNamespace(
            YTMusicError=YTMusicError, YTMusicUserError=YTMusicUserError
        ),
        "ytmusicapi.helpers": SimpleNamespace(
            get_authorization=lambda value: f"SAPISIDHASH hash-of-{value.split()[0]}",
            sapisid_from_cookie=_sapisid_from_cookie,
        ),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    return state


class TestOAuthLogin:
    def test_writes_the_token(self, oauth_env):
        path = run_oauth_login(console=_console())

        assert path == auth_token_path()
        assert json.loads(path.read_text()) == oauth_env["token"]
        assert oauth_env["device_code"] == "dev-1"

    def test_refuses_to_overwrite_without_force(self, oauth_env):
        auth_token_path().write_text("{}")
        with pytest.raises(AuthError, match="refusing to overwrite"):
            run_oauth_login(console=_console())
        run_oauth_login(force=True, console=_console())

    def test_google_error_is_surfaced(self, oauth_env):
        oauth_env["token"] = {"error": "access_denied", "error_description": "User said no"}
        with pytest.raises(AuthError, match=r"access_denied.*User said no"):
            run_oauth_login(console=_console())

    def test_missing_access_token_is_rejected(self, oauth_env):
        oauth_env["token"] = {"token_type": "Bearer"}
        with pytest.raises(AuthError, match="missing an access token"):
            run_oauth_login(console=_console())

    def test_requires_client_credentials(self, oauth_env, monkeypatch):
        monkeypatch.delenv("YTM_ORGANISER_OAUTH_CLIENT_SECRET")
        with pytest.raises(AuthError, match="YTM_ORGANISER_OAUTH_CLIENT_SECRET"):
            run_oauth_login(console=_console())

    def test_build_oauth_client_reads_environment(self, oauth_env):
        client: Any = build_oauth_client()
        assert (client.client_id, client.client_secret) == ("client-id", "client-secret")


class TestBrowserLogin:
    def test_headers_file(self, browser_env, tmp_path):
        headers = tmp_path / "headers.txt"
        headers.write_text(HEADERS)

        path = run_browser_login(console=_console(), headers_file=headers)

        saved = json.loads(path.read_text())
        assert path == browser_token_path()
        assert saved["cookie"] == COOKIE
        assert saved["authorization"] == "SAPISIDHASH hash-of-sapisid123"

    def test_piped_stdin(self, browser_env, monkeypatch):
        monkeypatch.setattr(sys, "stdin", io.StringIO(COOKIE))
        run_browser_login(console=_console())
        assert browser_env["headers"] == HEADERS

    def test_interactive_paste_reads_until_eof(self, browser_env, monkeypatch):
        lines = iter(HEADERS.splitlines())

        def _input(*_: object) -> str:
            try:
                return next(lines)
            except StopIteration:
                raise EOFError from None

        monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
        monkeypatch.setattr("builtins.input", _input)
        output = io.StringIO()

        run_browser_login(console=Console(file=output, width=120))

        assert browser_env["headers"] == HEADERS
        assert "Copy as cURL" in output.getvalue()

    def test_refuses_to_overwrite_without_force(self, browser_env, tmp_path):
        browser_token_path().write_text("{}")
        headers = tmp_path / "headers.txt"
        headers.write_text(HEADERS)
        with pytest.raises(AuthError, match="refusing to overwrite"):
            run_browser_login(console=_console(), headers_file=headers)
        run_browser_login(force=True, console=_console(), headers_file=headers)

    def test_unreadable_headers_file(self, browser_env, tmp_path):
        with pytest.raises(AuthError, match="could not read --headers-file"):
            run_browser_login(console=_console(), headers_file=tmp_path / "missing.txt")

    def test_empty_input(self, browser_env, tmp_path):
        headers = tmp_path / "headers.txt"
        headers.write_text("   \n")
        with pytest.raises(AuthError, match="no input received"):
            run_browser_login(console=_console(), headers_file=headers)

    @pytest.mark.parametrize(
        ("error", "message"),
        [
            (YTMusicUserError("bad headers"), "make sure it's the"),
            (YTMusicError("garbled"), "failed to parse pasted input"),
        ],
    )
    def test_ytmusicapi_errors_become_auth_errors(self, browser_env, tmp_path, error, message):
        browser_env["error"] = error
        headers = tmp_path / "headers.txt"
        headers.write_text(HEADERS)
        with pytest.raises(AuthError, match=message):
            run_browser_login(console=_console(), headers_file=headers)

    def test_cookie_without_sapisid_is_rejected(self, browser_env, tmp_path):
        headers = tmp_path / "headers.txt"
        headers.write_text("cookie: SID=abc\nx-goog-authuser: 0")
        with pytest.raises(AuthError, match="__Secure-3PAPISID"):
            run_browser_login(console=_console(), headers_file=headers)


class TestEnsureBrowserAuthorization:
    def test_keeps_an_existing_sapisidhash(self, browser_env, tmp_path):
        path = tmp_path / "browser.json"
        original = {"cookie": COOKIE, "authorization": "SAPISIDHASH real"}
        path.write_text(json.dumps(original))
        auth._ensure_browser_authorization(path)
        assert json.loads(path.read_text()) == original

    def test_requires_a_cookie(self, browser_env, tmp_path):
        path = tmp_path / "browser.json"
        path.write_text(json.dumps({"x-goog-authuser": "0"}))
        with pytest.raises(AuthError, match="missing a cookie"):
            auth._ensure_browser_authorization(path)


class TestTokenFiles:
    def test_missing_file_returns_none(self):
        assert load_token_payload() is None

    def test_corrupt_file_raises(self):
        auth_token_path().write_text("{not json")
        with pytest.raises(AuthError, match="unreadable or corrupt"):
            load_token_payload()

    def test_non_object_raises(self):
        auth_token_path().write_text("[1, 2]")
        with pytest.raises(AuthError, match="JSON object"):
            load_token_payload()

    def test_describe_missing_explicit_path(self, tmp_path):
        assert describe_token(tmp_path / "oauth.json") is None

    def test_label_without_cookie_or_token(self):
        auth_token_path().write_text(json.dumps({"refresh_token": "r"}))
        info = describe_token()
        assert info is not None
        assert info.account_label == "YTM account"
        assert info.expires_at is None

    def test_delete_missing_explicit_path(self, tmp_path):
        assert delete_token(tmp_path / "nothing.json") is False
