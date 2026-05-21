"""Unit tests for :func:`ytm_organiser.library.compute_library_diff`."""

from __future__ import annotations

from ytm_organiser.library import compute_library_diff

from tests.builders import album, artist, snapshot, track


def test_diff_against_none_reports_everything_as_added():
    fresh = snapshot(
        artists=[artist("UC1", "A")],
        albums=[album("MPREb_1", "Alb")],
        tracks=[track("vid_1")],
    )
    diff = compute_library_diff(None, fresh)
    assert diff.has_changes
    assert len(diff.added_artists) == 1
    assert diff.removed_artists == ()
    assert len(diff.added_tracks) == 1


def test_diff_against_identical_snapshot_has_no_changes():
    snap = snapshot(
        artists=[artist("UC1")],
        albums=[album("MPREb_1")],
        tracks=[track("vid_1")],
    )
    diff = compute_library_diff(snap, snap)
    assert not diff.has_changes


def test_diff_added_and_removed():
    cached = snapshot(
        artists=[artist("UC1"), artist("UC2")],
        tracks=[track("vid_a"), track("vid_b")],
        snapshot_id="old",
    )
    fresh = snapshot(
        artists=[artist("UC1"), artist("UC3")],  # UC2 removed, UC3 added
        tracks=[track("vid_a"), track("vid_c")],  # vid_b removed, vid_c added
        snapshot_id="new",
    )
    diff = compute_library_diff(cached, fresh)
    assert [a.browse_id for a in diff.added_artists] == ["UC3"]
    assert [a.browse_id for a in diff.removed_artists] == ["UC2"]
    assert [t.video_id for t in diff.added_tracks] == ["vid_c"]
    assert [t.video_id for t in diff.removed_tracks] == ["vid_b"]


def test_diff_ignores_metadata_changes_with_same_id():
    # An artist whose name changed but id is the same is NOT a diff
    # entry — we track changes by identifier, not by name.
    cached = snapshot(
        artists=[artist("UC1", "Old Name")],
        tracks=[],
        snapshot_id="old",
    )
    fresh = snapshot(
        artists=[artist("UC1", "New Name")],
        tracks=[],
        snapshot_id="new",
    )
    diff = compute_library_diff(cached, fresh)
    assert not diff.has_changes
