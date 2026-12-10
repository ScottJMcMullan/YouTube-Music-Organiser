"""End-to-end tests for :func:`ytm_organiser.runner.run_sync` against a fake client."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
from rich.console import Console
from ytm_organiser.errors import AuthError, YTMClientError
from ytm_organiser.runner import EXIT_ERROR, EXIT_OK, run_sync
from ytm_organiser.ytm_client import YTMClient

from tests.builders import artist, remote_playlist, track
from tests.fakes import FakeYTMClient, as_client

if TYPE_CHECKING:
    from pathlib import Path

RULES_YAML = """\
version: 1
playlists:
  Folk Metal:
    include:
      - artist: {id: UC_TheHu}
"""


@pytest.fixture
def rules_path(tmp_path: Path) -> Path:
    path = tmp_path / "rules.yaml"
    path.write_text(RULES_YAML, encoding="utf-8")
    return path


@pytest.fixture
def fake() -> FakeYTMClient:
    return FakeYTMClient(
        artists=[artist("UC_TheHu", "The Hu")],
        tracks=[
            track("vid_wolf", "Wolf Totem", artist_browse_id="UC_TheHu", artist_name="The Hu"),
            track("vid_yuve", "Yuve Yuve Yu", artist_browse_id="UC_TheHu", artist_name="The Hu"),
        ],
    )


class _Out:
    def __init__(self) -> None:
        self.buffer = io.StringIO()
        self.console = Console(file=self.buffer, force_terminal=False, width=120, soft_wrap=True)

    @property
    def text(self) -> str:
        return self.buffer.getvalue()


def _sync(
    rules_path: Path,
    fake: FakeYTMClient | None,
    *,
    apply: bool = False,
    refresh: bool = True,
    strict: bool = False,
    scope: tuple[str, ...] | None = None,
) -> tuple[int, str]:
    out = _Out()
    code = run_sync(
        rules_path=rules_path,
        apply=apply,
        refresh=refresh,
        strict=strict,
        scope=scope,
        console=out.console,
        client=as_client(fake) if fake is not None else None,
    )
    return code, out.text


def test_dry_run_prints_plan_and_writes_nothing(rules_path, fake):
    code, text = _sync(rules_path, fake)

    assert code == EXIT_OK
    assert "CREATE" in text
    assert "Wolf Totem" in text
    assert "--apply" in text
    assert fake.calls == []


def test_apply_creates_the_playlist(rules_path, fake):
    code, text = _sync(rules_path, fake, apply=True)

    assert code == EXIT_OK
    create, add = fake.calls
    assert create.method == "create_playlist"
    assert create.kwargs["title"] == "Folk Metal"
    assert add.method == "add_playlist_items"
    assert sorted(add.kwargs["video_ids"]) == ["vid_wolf", "vid_yuve"]
    assert "Execution run" in text
    assert "Folk Metal" in text


def test_apply_with_nothing_to_do_makes_no_calls(rules_path, fake):
    fake.playlists = {
        "PL1": remote_playlist(
            "PL1", "Folk Metal", entries=[("vid_wolf", "s1"), ("vid_yuve", "s2")]
        )
    }

    code, text = _sync(rules_path, fake, apply=True)

    assert code == EXIT_OK
    assert fake.calls == []
    assert "Nothing to do" in text


def test_apply_reports_partial_failures(rules_path, fake):
    fake.playlists = {
        "PL1": remote_playlist("PL1", "Folk Metal", entries=[("vid_stray", "s9")]),
    }
    fake.add_failure_for = {"vid_yuve"}
    fake.remove_failure_for = {"vid_stray"}

    code, text = _sync(rules_path, fake, apply=True)

    assert code == EXIT_ERROR
    assert "add failed vid_yuve" in text
    assert "remove failed vid_stray" in text


def test_apply_reports_playlist_creation_errors(rules_path, fake, monkeypatch):
    def _fail(**_: object) -> str:
        raise YTMClientError("quota exceeded")

    monkeypatch.setattr(fake, "create_playlist", _fail)

    code, text = _sync(rules_path, fake, apply=True)

    assert code == EXIT_ERROR
    assert "quota exceeded" in text


def test_uses_cached_snapshot_without_refresh(rules_path, fake):
    _sync(rules_path, fake)
    fake.tracks = []

    code, text = _sync(rules_path, fake, refresh=False)

    assert code == EXIT_OK
    assert "Wolf Totem" in text


def test_missing_snapshot_without_refresh_fails(rules_path, fake):
    code, text = _sync(rules_path, fake, refresh=False)

    assert code == EXIT_ERROR
    assert "No library snapshot cached" in text


def test_missing_rules_file_returns_config_exit_code(tmp_path, fake):
    code, text = _sync(tmp_path / "absent.yaml", fake)

    assert code == 2
    assert "absent.yaml" in text


def test_auth_error_when_no_credentials(rules_path, monkeypatch):
    def _no_creds(cls: type[YTMClient], token_path: Path | None = None) -> YTMClient:
        raise AuthError("no credentials found")

    monkeypatch.setattr(YTMClient, "from_default_token", classmethod(_no_creds))

    code, text = _sync(rules_path, None)

    assert code == AuthError.exit_code
    assert "no credentials found" in text


def test_remote_fetch_error_is_reported(rules_path, fake, monkeypatch):
    def _fail() -> list[tuple[str, str]]:
        raise YTMClientError("playlist listing failed")

    monkeypatch.setattr(fake, "fetch_library_playlists", _fail)

    code, text = _sync(rules_path, fake)

    assert code == YTMClientError.exit_code
    assert "playlist listing failed" in text


def test_unknown_scope_is_a_plan_error(rules_path, fake):
    code, text = _sync(rules_path, fake, scope=("Nope",))

    assert code == 7
    assert "Nope" in text


def test_strict_turns_warnings_into_errors(tmp_path, fake):
    path = tmp_path / "rules.yaml"
    path.write_text(RULES_YAML.replace("UC_TheHu", "UC_Missing"), encoding="utf-8")

    code, _ = _sync(path, fake, strict=True)

    assert code == 7
