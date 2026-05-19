"""Smoke tests for :mod:`ytm_organiser.render`.

Rendering is presentation logic — we don't pixel-compare. The tests here
verify that the renderer produces output, includes the expected entity
labels and reasons, and gracefully handles the no-change case.
"""

from __future__ import annotations

import io

from rich.console import Console
from ytm_organiser.planner import plan
from ytm_organiser.render import render_plan, render_plan_compact

from tests.builders import artist, remote, remote_playlist, rules, snapshot, track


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
