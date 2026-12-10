"""Smoke tests for :mod:`ytm_organiser.render`.

Rendering is presentation logic — we don't pixel-compare. The tests here
verify that the renderer produces output, includes the expected entity
labels and reasons, and gracefully handles the no-change case.
"""

from __future__ import annotations

import io
from collections.abc import Callable

from rich.console import Console
from ytm_organiser.audit import audit_library
from ytm_organiser.library import compute_library_diff
from ytm_organiser.planner import plan
from ytm_organiser.render import (
    render_audit_report,
    render_library_diff,
    render_plan,
    render_plan_compact,
)

from tests.builders import album, artist, remote, remote_playlist, rules, snapshot, track


def _hu_plan():
    lib = snapshot(
        artists=[artist("UC_TheHu", "The Hu")],
        tracks=[
            track(
                "vid_wolf",
                "Wolf Totem",
                artist_browse_id="UC_TheHu",
                artist_name="The Hu",
            )
        ],
    )
    rf = rules({"fm": {"title": "Folk Metal", "include": [{"artist": {"id": "UC_TheHu"}}]}})
    return plan(rf, lib, remote(), rules_hash="abc")


def _render_to_string(plan_obj) -> str:
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, width=120)
    render_plan(plan_obj, console)
    return buf.getvalue()


class TestRenderPlan:
    def test_create_action_emits_summary(self):
        out = _render_to_string(_hu_plan())
        assert "CREATE" in out
        assert "Folk Metal" in out
        assert "Wolf Totem" in out
        assert "artist:The Hu" in out
        assert "1 addition" in out

    def test_warnings_block_appears(self):
        # Reference an artist not in the library — emits stale-id + empty-match warnings.
        lib = snapshot(tracks=[])
        rf = rules({"fm": {"title": "FM", "include": [{"artist": {"id": "UC_Missing"}}]}})
        sp = plan(rf, lib, remote(), rules_hash="abc")
        out = _render_to_string(sp)
        assert "warning" in out.lower()

    def test_no_changes_path(self):
        # Build a plan that's a noop by giving an existing remote that matches.
        lib = snapshot(
            tracks=[track("vid_a")],
        )
        rf = rules({"fm": {"title": "FM", "include": [{"track": {"id": "vid_a"}}]}})
        sp = plan(
            rf,
            lib,
            remote({"fm": remote_playlist("PL", "FM", entries=[("vid_a", "set")])}),
            rules_hash="abc",
        )
        out = _render_to_string(sp)
        assert "Nothing to do" in out

    def test_compact_renderer(self):
        buf = io.StringIO()
        console = Console(file=buf, force_terminal=False, width=80)
        render_plan_compact(_hu_plan(), console)
        text = buf.getvalue()
        assert "add" in text
        assert "remove" in text


def _capture(render: Callable[[Console], None]) -> str:
    buf = io.StringIO()
    render(Console(file=buf, force_terminal=False, width=160))
    return buf.getvalue()


class TestRenderPlanNoop:
    def test_show_noop_lists_unchanged_playlists(self):
        lib = snapshot(tracks=[track("vid_a")])
        rf = rules({"fm": {"title": "FM", "include": [{"track": {"id": "vid_a"}}]}})
        sp = plan(
            rf,
            lib,
            remote({"fm": remote_playlist("PL", "FM", entries=[("vid_a", "set")])}),
            rules_hash="abc",
        )
        out = _capture(lambda c: render_plan(sp, c, show_noop=True))
        assert "NOOP" in out
        assert "(no changes)" in out


class TestRenderAuditReport:
    @staticmethod
    def _orphan_library():
        return snapshot(
            artists=[artist(f"UC{i}", f"Band {i}") for i in range(3)],
            albums=[album(f"MPREb_{i}", f"Album {i}", artist_browse_id=f"UC{i}") for i in range(3)],
            tracks=[
                track(
                    f"vid_{i}", f"Song {i}", artist_browse_id=f"UC{i}", album_browse_id=f"MPREb_{i}"
                )
                for i in range(3)
            ],
        )

    def test_truncates_orphan_lists(self):
        rf = rules({"stale": {"include": [{"artist": {"id": "UC_Gone"}}]}})
        report = audit_library(rf, self._orphan_library())

        out = _capture(lambda c: render_audit_report(report, c, limit=1))

        assert "Orphan artists (3 total)" in out
        assert "Orphan albums (3 total)" in out
        assert "Orphan tracks (3 total)" in out
        assert "2 more. Pass --show-all" in out
        assert "2 more orphan track(s)" in out
        assert "Stale rule references" in out

    def test_show_all_lists_everything(self):
        rf = rules({"stale": {"include": [{"artist": {"id": "UC_Gone"}}]}})
        report = audit_library(rf, self._orphan_library())

        out = _capture(lambda c: render_audit_report(report, c, limit=1, show_all=True))

        assert "Song 2" in out
        assert "more" not in out

    def test_full_coverage_message(self):
        lib = snapshot(
            artists=[artist("UC1", "The Hu")], tracks=[track("vid_1", artist_browse_id="UC1")]
        )
        rf = rules({"all": {"include": [{"artist": {"id": "UC1"}}]}})

        out = _capture(lambda c: render_audit_report(audit_library(rf, lib), c))

        assert "Every library entity is claimed" in out


class TestRenderLibraryDiff:
    def test_no_changes(self):
        snap = snapshot(tracks=[track("vid_1")])
        out = _capture(lambda c: render_library_diff(compute_library_diff(snap, snap), c))
        assert "No changes since the last" in out

    def test_lists_and_truncates_changes(self):
        cached = snapshot(
            artists=[artist("UC_old", "Old Band")],
            albums=[album("MPREb_old", "Old Album")],
            tracks=[track("vid_old", "Old Song")],
            snapshot_id="old",
        )
        fresh = snapshot(
            artists=[artist(f"UC{i}", f"New Band {i}") for i in range(3)],
            albums=[album(f"MPREb_{i}", f"New Album {i}") for i in range(3)],
            tracks=[track(f"vid_{i}", f"New Song {i}", artist_name="The Hu") for i in range(3)],
            snapshot_id="new",
        )
        diff = compute_library_diff(cached, fresh)

        out = _capture(lambda c: render_library_diff(diff, c, limit=2))

        assert "Added artists (3)" in out
        assert "Removed artists (1)" in out
        assert "Removed albums (1)" in out
        assert "Added tracks (3)" in out
        assert "Old Song" in out
        assert "1 more. Pass --show-all" in out
        assert "New Song 2" not in out
