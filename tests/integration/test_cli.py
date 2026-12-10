"""CLI plumbing tests through Typer's :class:`~typer.testing.CliRunner`.

The fake client is patched in at :class:`YTMClient`'s credential
constructors, so every command runs its real code path without the network.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from rich.console import Console
from typer.testing import CliRunner
from ytm_organiser import __version__, auth, bootstrap
from ytm_organiser.cli import app
from ytm_organiser.commands import auth_cmd, init_cmd, library_cmd, sync_cmd
from ytm_organiser.errors import BootstrapError
from ytm_organiser.paths import auth_token_path, browser_token_path, proposals_dir
from ytm_organiser.ytm_client import YTMClient

from tests.builders import album, artist, track
from tests.fakes import FakeYTMClient, as_client

if TYPE_CHECKING:
    from typer.testing import Result

RULES_YAML = """\
version: 1
playlists:
  Folk Metal:
    include:
      - artist: {id: UC_TheHu}
"""

PROPOSAL_TS = "20261210T010203Z"

runner = CliRunner()

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _invoke(*args: str) -> Result:
    return runner.invoke(app, list(args))


def _plain(text: str) -> str:
    """Drop colour codes; Typer forces colour when ``GITHUB_ACTIONS`` is set."""
    return _ANSI.sub("", text)


@pytest.fixture(autouse=True)
def wide_consoles(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop Rich wrapping output, which splits asserted phrases and long temp paths."""
    for module in (auth_cmd, init_cmd, library_cmd, sync_cmd):
        monkeypatch.setattr(module, "console", Console(width=200, soft_wrap=True))


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeYTMClient:
    client = FakeYTMClient(
        artists=[artist("UC_TheHu", "The Hu"), artist("UC_Orphan", "Forgotten Band")],
        albums=[album("MPREb_Gereg", "The Gereg", artist_browse_id="UC_TheHu")],
        tracks=[
            track("vid_wolf", "Wolf Totem", artist_browse_id="UC_TheHu", artist_name="The Hu"),
            track("vid_lost", "Lost Song", artist_browse_id="UC_Orphan"),
        ],
    )

    def _build(cls: type[YTMClient], token_path: Path | None = None) -> YTMClient:
        return as_client(client)

    monkeypatch.setattr(YTMClient, "from_default_credentials", classmethod(_build))
    monkeypatch.setattr(YTMClient, "from_default_token", classmethod(_build))
    return client


@pytest.fixture
def rules_path(tmp_path: Path) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(RULES_YAML, encoding="utf-8")
    return path


class TestTopLevel:
    def test_version(self):
        result = _invoke("--version")
        assert result.exit_code == 0
        assert __version__ in result.output

    def test_no_args_shows_help(self):
        result = _invoke()
        assert "Usage" in result.output
        assert "sync" in result.output


class TestSync:
    def test_dry_run(self, fake, rules_path):
        result = _invoke("sync", "--rules", str(rules_path), "--refresh")
        assert result.exit_code == 0, result.output
        assert "Wolf Totem" in result.output
        assert fake.calls == []

    def test_apply_scoped_to_one_playlist(self, fake, rules_path):
        result = _invoke(
            "sync", "--rules", str(rules_path), "--refresh", "--apply", "-p", "Folk Metal"
        )
        assert result.exit_code == 0, result.output
        assert fake.calls[0].method == "create_playlist"

    def test_missing_rules_exits_with_config_code(self, fake, tmp_path):
        result = _invoke("sync", "--rules", str(tmp_path / "nope.yaml"))
        assert result.exit_code == 2


class TestAuth:
    def test_status_without_credentials(self):
        result = _invoke("auth", "status")
        assert result.exit_code == 1
        assert "No credentials" in result.output

    def test_status_with_browser_credentials(self):
        browser_token_path().write_text(json.dumps({"cookie": "SID=abcdefghij"}))
        result = _invoke("auth", "status")
        assert result.exit_code == 0
        assert "browser" in result.output
        assert "n/a" in result.output

    def test_status_with_oauth_credentials(self):
        auth_token_path().write_text(json.dumps({"access_token": "ya29.xyz", "expires_in": 3600}))
        result = _invoke("auth", "status")
        assert result.exit_code == 0
        assert "oauth" in result.output

    def test_logout_deletes_credentials(self):
        browser_token_path().write_text("{}")
        result = _invoke("auth", "logout")
        assert "Credentials deleted" in result.output
        assert not browser_token_path().exists()

    def test_logout_with_nothing_to_delete(self):
        result = _invoke("auth", "logout")
        assert "No credentials to delete" in result.output

    def test_login_defaults_to_browser(self, monkeypatch, tmp_path):
        seen: dict[str, object] = {}

        def _fake_login(**kwargs: object) -> Path:
            seen.update(kwargs)
            return tmp_path / "browser.json"

        monkeypatch.setattr(auth, "run_browser_login", _fake_login)
        headers = tmp_path / "headers.txt"
        result = _invoke("auth", "login", "--force", "--headers-file", str(headers))
        assert result.exit_code == 0, result.output
        assert "browser credentials stored" in result.output
        assert seen["force"] is True
        assert seen["headers_file"] == headers

    def test_login_oauth(self, monkeypatch, tmp_path):
        monkeypatch.setattr(auth, "run_oauth_login", lambda **_: tmp_path / "oauth.json")
        result = _invoke("auth", "login", "--oauth")
        assert result.exit_code == 0, result.output
        assert "OAuth credentials stored" in result.output

    def test_login_oauth_rejects_headers_file(self, monkeypatch, tmp_path):
        monkeypatch.setattr(auth, "run_oauth_login", lambda **_: tmp_path / "oauth.json")
        result = _invoke("auth", "login", "--oauth", "--headers-file", "x.txt")
        assert result.exit_code == 2
        assert "--headers-file" in _plain(result.output)


class TestLibrary:
    def test_show_and_export_need_a_snapshot(self):
        for command in ("show", "export", "audit"):
            result = _invoke("library", command)
            assert result.exit_code == 1, command
            assert "No snapshot cached" in result.output

    def test_refresh_then_show(self, fake):
        result = _invoke("library", "refresh")
        assert result.exit_code == 0, result.output
        assert "2 artists, 1 albums, 2 tracks" in result.output

        result = _invoke("library", "show")
        assert result.exit_code == 0
        assert "Tracks" in result.output

    def test_export_json_only(self, fake):
        _invoke("library", "refresh")
        result = _invoke("library", "export", "--json")
        assert result.exit_code == 0
        assert "SYSTEM PROMPT" not in result.output
        assert "vid_wolf" in result.output

    def test_export_full_prompt(self, fake):
        _invoke("library", "refresh")
        result = _invoke("library", "export")
        assert result.exit_code == 0
        assert "=== SYSTEM PROMPT ===" in result.output
        assert "```json" in result.output

    def test_audit_lists_orphans(self, fake, rules_path):
        _invoke("library", "refresh")
        result = _invoke("library", "audit", "--rules", str(rules_path), "--show-all")
        assert result.exit_code == 0, result.output
        assert "Forgotten Band" in result.output

    def test_diff_shows_new_tracks(self, fake):
        _invoke("library", "refresh")
        fake.tracks = [*fake.tracks, track("vid_new", "Brand New")]
        result = _invoke("library", "diff")
        assert result.exit_code == 0, result.output
        assert "Brand New" in result.output


class TestInit:
    def test_list_with_no_proposals(self):
        result = _invoke("init", "list")
        assert result.exit_code == 0
        assert "No proposals" in result.output

    def test_list_and_accept_a_proposal(self, tmp_path):
        (proposals_dir() / f"{PROPOSAL_TS}.yaml").write_text(RULES_YAML)

        result = _invoke("init", "list")
        assert PROPOSAL_TS in result.output
        assert "Folk Metal" in result.output

        out = tmp_path / "rules.yaml"
        result = _invoke("init", "--accept", PROPOSAL_TS, "--out", str(out))
        assert result.exit_code == 0, result.output
        assert out.read_text() == RULES_YAML

    def test_accept_unknown_proposal_fails(self, tmp_path):
        result = _invoke("init", "--accept", PROPOSAL_TS, "--out", str(tmp_path / "r.yaml"))
        assert isinstance(result.exception, BootstrapError)

    def test_generate_calls_bootstrap(self, monkeypatch, tmp_path):
        seen: dict[str, object] = {}

        class _Result:
            proposal_path = tmp_path / f"{PROPOSAL_TS}.yaml"
            timestamp = PROPOSAL_TS

        def _fake_bootstrap(**kwargs: object) -> _Result:
            seen.update(kwargs)
            return _Result()

        monkeypatch.setattr(bootstrap, "run_bootstrap", _fake_bootstrap)
        result = _invoke("init", "--yes", "--refine", "stricter folk")
        assert result.exit_code == 0, result.output
        assert f"init --accept {PROPOSAL_TS}" in result.output
        assert seen == {"refine": "stricter folk", "skip_confirmation": True}
