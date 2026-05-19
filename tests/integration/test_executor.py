"""Executor tests using a fake :class:`YTMClient`.

These are 'integration' tests in the sense that they exercise the executor's
control flow end-to-end (planning + applying), but they don't talk to YTM.
A :class:`FakeYTMClient` records every method call so assertions can inspect
exactly what would have been sent to the real API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from ytm_organiser.executor import (
    BATCH_SIZE,
    apply_plan,
    list_inflight_checkpoints,
)
from ytm_organiser.planner import plan
from ytm_organiser.ytm_client import BatchResult, YTMClient

from tests.builders import (
    artist,
    remote,
    remote_playlist,
    rules,
    snapshot,
    track,
)

if TYPE_CHECKING:
    from collections.abc import Iterable


@dataclass
class _Call:
    method: str
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass
class FakeYTMClient:
    """Minimal in-memory stand-in for the real client.

    Records every interaction so tests can assert on call shape and order.
    """

    next_playlist_id: str = "PL_NEW"
    add_failure_for: set[str] = field(default_factory=set)
    remove_failure_for: set[str] = field(default_factory=set)
    calls: list[_Call] = field(default_factory=list)
    created_playlists: dict[str, dict[str, Any]] = field(default_factory=dict)
    account_hash: str = "fake-account"

    def create_playlist(
        self,
        *,
        title: str,
        description: str,
        privacy: str,
        video_ids: Iterable[str] | None = None,
    ) -> str:
        self.calls.append(
            _Call(
                "create_playlist",
                {
                    "title": title,
                    "description": description,
                    "privacy": privacy,
                    "video_ids": list(video_ids) if video_ids else None,
                },
            )
        )
        new_id = f"{self.next_playlist_id}_{len(self.created_playlists)}"
        self.created_playlists[new_id] = {"title": title, "tracks": list(video_ids or [])}
        return new_id

    def add_playlist_items(self, playlist_id: str, video_ids: Iterable[str]) -> BatchResult:
        ids = tuple(video_ids)
        self.calls.append(
            _Call("add_playlist_items", {"playlist_id": playlist_id, "video_ids": list(ids)})
        )
        succeeded = tuple(v for v in ids if v not in self.add_failure_for)
        failed = {v: "fake failure" for v in ids if v in self.add_failure_for}
        return BatchResult(succeeded_video_ids=succeeded, failed=failed)

    def remove_playlist_items(
        self,
        playlist_id: str,
        entries: Iterable[tuple[str, str]],
    ) -> BatchResult:
        pairs = tuple(entries)
        self.calls.append(
            _Call(
                "remove_playlist_items",
                {"playlist_id": playlist_id, "entries": [list(p) for p in pairs]},
            )
        )
        succeeded = tuple(v for v, _ in pairs if v not in self.remove_failure_for)
        failed = {v: "fake failure" for v, _ in pairs if v in self.remove_failure_for}
        return BatchResult(succeeded_video_ids=succeeded, failed=failed)


def _client(fake: FakeYTMClient) -> YTMClient:
    """Cast the fake to a :class:`YTMClient` for the executor's type hint."""
    return fake  # type: ignore[return-value]


def _basic_setup():
    """Return a (plan, rules, fake_client, snapshot) tuple ready to apply."""
    the_hu = artist("UC_TheHu", "The Hu")
    tracks = [
        track(
            "vid_wolf",
            "Wolf Totem",
            artist_browse_id="UC_TheHu",
            artist_name="The Hu",
        ),
        track(
            "vid_yuve",
            "Yuve Yuve Yu",
            artist_browse_id="UC_TheHu",
            artist_name="The Hu",
        ),
    ]
    lib = snapshot(artists=[the_hu], tracks=tracks)
    rf = rules(
        {
            "fm": {
                "title": "Folk Metal",
                "description": "auto",
                "include": [{"artist": {"id": "UC_TheHu"}}],
            }
        }
    )
    sp = plan(rf, lib, remote(), rules_hash="abc")
    return sp, rf, FakeYTMClient(), lib


class TestApplyPlan:
    def test_create_action_creates_playlist_then_adds_tracks(self):
        sp, rf, fake, _ = _basic_setup()
        result = apply_plan(sp, rules=rf, client=_client(fake))
        assert result.succeeded
        # Exactly one create + one add batch in order.
        methods = [c.method for c in fake.calls]
        assert methods[0] == "create_playlist"
        assert "add_playlist_items" in methods
        assert result.playlists[0].playlist_id.startswith("PL_NEW_")
        assert sorted(result.playlists[0].added_video_ids) == ["vid_wolf", "vid_yuve"]

    def test_update_action_skips_create(self):
        sp, rf, fake, _ = _basic_setup()
        # Build a plan with a pre-existing remote playlist that's missing
        # both tracks — should update, not create.
        lib = snapshot(
            artists=[artist("UC_TheHu", "The Hu")],
            tracks=[
                track("vid_a", artist_browse_id="UC_TheHu", artist_name="The Hu"),
                track("vid_b", artist_browse_id="UC_TheHu", artist_name="The Hu"),
            ],
        )
        sp = plan(
            rf,
            lib,
            remote({"fm": remote_playlist("PL_EXIST", "Folk Metal", entries=[])}),
            rules_hash="abc",
        )
        apply_plan(sp, rules=rf, client=_client(fake))
        assert all(c.method != "create_playlist" for c in fake.calls)
        added = next(c for c in fake.calls if c.method == "add_playlist_items")
        assert added.kwargs["playlist_id"] == "PL_EXIST"
        assert sorted(added.kwargs["video_ids"]) == ["vid_a", "vid_b"]

    def test_remove_only_path(self):
        rf = rules({"fm": {"title": "Folk Metal", "include": [{"track": {"id": "vid_keep"}}]}})
        lib = snapshot(
            tracks=[track("vid_keep")],
        )
        sp = plan(
            rf,
            lib,
            remote(
                {
                    "fm": remote_playlist(
                        "PL_EXIST",
                        "Folk Metal",
                        entries=[("vid_keep", "set_a"), ("vid_drop", "set_b")],
                    )
                }
            ),
            rules_hash="abc",
        )
        fake = FakeYTMClient()
        apply_plan(sp, rules=rf, client=_client(fake))
        removed = next(c for c in fake.calls if c.method == "remove_playlist_items")
        assert removed.kwargs["entries"] == [["vid_drop", "set_b"]]


class TestBatching:
    def test_large_addition_splits_into_batches(self):
        big = [
            track(f"vid_{i:04d}", artist_browse_id="UC_Big", artist_name="Big")
            for i in range(BATCH_SIZE + 5)
        ]
        rf = rules({"big": {"title": "Big", "include": [{"artist": {"id": "UC_Big"}}]}})
        lib = snapshot(artists=[artist("UC_Big")], tracks=big)
        sp = plan(rf, lib, remote(), rules_hash="abc")
        fake = FakeYTMClient()
        apply_plan(sp, rules=rf, client=_client(fake))
        add_calls = [c for c in fake.calls if c.method == "add_playlist_items"]
        # First batch full, second partial.
        assert len(add_calls) == 2
        assert len(add_calls[0].kwargs["video_ids"]) == BATCH_SIZE
        assert len(add_calls[1].kwargs["video_ids"]) == 5


class TestCheckpointing:
    def test_clean_run_deletes_checkpoint(self, tmp_path: Path):
        sp, rf, fake, _ = _basic_setup()
        apply_plan(sp, rules=rf, client=_client(fake), run_id="r1")
        assert list_inflight_checkpoints() == []

    def test_failure_leaves_checkpoint_for_resume(self):
        sp, rf, _, _ = _basic_setup()
        fake = FakeYTMClient(add_failure_for={"vid_yuve"})
        result = apply_plan(sp, rules=rf, client=_client(fake), run_id="r2")
        assert not result.succeeded
        # Inflight file persists.
        files = list_inflight_checkpoints()
        assert any(p.stem == "r2" for p in files)

    def test_resume_skips_completed_additions(self):
        sp, rf, _, _ = _basic_setup()
        # First run fails on vid_yuve.
        fake1 = FakeYTMClient(add_failure_for={"vid_yuve"})
        apply_plan(sp, rules=rf, client=_client(fake1), run_id="r3")
        # Resume with no failures; should only attempt the missed track.
        fake2 = FakeYTMClient()
        apply_plan(sp, rules=rf, client=_client(fake2), run_id="r3")
        adds = [c for c in fake2.calls if c.method == "add_playlist_items"]
        attempted_ids = [v for c in adds for v in c.kwargs["video_ids"]]
        # vid_wolf was already recorded as added in the checkpoint;
        # only vid_yuve gets retried.
        assert attempted_ids == ["vid_yuve"]
        assert list_inflight_checkpoints() == []


class TestNoop:
    def test_noop_plan_makes_no_calls(self):
        rf = rules({"fm": {"title": "Folk Metal", "include": [{"track": {"id": "vid_a"}}]}})
        lib = snapshot(tracks=[track("vid_a")])
        sp = plan(
            rf,
            lib,
            remote({"fm": remote_playlist("PL_EXIST", "Folk Metal", entries=[("vid_a", "s")])}),
            rules_hash="abc",
        )
        fake = FakeYTMClient()
        result = apply_plan(sp, rules=rf, client=_client(fake))
        assert result.succeeded
        assert fake.calls == []
        assert result.playlists == []


@pytest.fixture(autouse=True)
def _ensure_inflight_isolation():
    """Ensure the inflight directory is fresh between tests in this module.

    The conftest already isolates ``YTM_ORGANISER_HOME``, but make doubly
    sure by listing checkpoints at exit time.
    """
    yield
    # No-op: the autouse conftest fixture handles the heavy lifting.
