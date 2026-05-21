"""Unit tests for :mod:`ytm_organiser.audit`."""

from __future__ import annotations

from ytm_organiser.audit import audit_library

from tests.builders import album, artist, rules, snapshot, track


def test_coverage_when_every_track_is_claimed():
    lib = snapshot(
        artists=[artist("UC1", "The Hu")],
        albums=[album("MPREb_1", "Gereg", artist_browse_id="UC1")],
        tracks=[
            track("vid_a", artist_browse_id="UC1", album_browse_id="MPREb_1"),
            track("vid_b", artist_browse_id="UC1", album_browse_id="MPREb_1"),
        ],
    )
    rf = rules({"Folk Metal": {"include": [{"artist": {"id": "UC1"}}]}})

    report = audit_library(rf, lib)

    assert report.total_tracks == 2
    assert report.covered_tracks == 2
    assert report.coverage_track_pct == 100.0
    assert report.orphan_artists == ()
    assert report.orphan_albums == ()
    assert report.orphan_tracks == ()


def test_orphan_artists_listed_when_no_rule_matches():
    lib = snapshot(
        artists=[
            artist("UC1", "Claimed Artist"),
            artist("UC2", "Forgotten Artist"),
            artist("UC3", "Another Forgotten"),
        ],
        tracks=[
            track("vid_1", artist_browse_id="UC1"),
            track("vid_2", artist_browse_id="UC2"),
            track("vid_3", artist_browse_id="UC2"),
            track("vid_4", artist_browse_id="UC3"),
        ],
    )
    rf = rules({"Claimed": {"include": [{"artist": {"id": "UC1"}}]}})

    report = audit_library(rf, lib)

    assert report.covered_artists == 1
    assert report.total_artists == 3
    orphan_ids = [c.entity_id for c in report.orphan_artists]
    assert orphan_ids == ["UC2", "UC3"]  # UC2 has more tracks so sorts first
    assert report.orphan_artists[0].library_tracks == 2
    assert report.orphan_artists[1].library_tracks == 1


def test_album_rule_covers_artist_too():
    # An album rule that covers all an artist's tracks should count the
    # artist as "covered" — coverage is about whether ≥1 track is claimed.
    lib = snapshot(
        artists=[artist("UC1", "A")],
        albums=[album("MPREb_1", "Only Album", artist_browse_id="UC1")],
        tracks=[
            track("vid_a", artist_browse_id="UC1", album_browse_id="MPREb_1"),
        ],
    )
    rf = rules({"Only Album": {"include": [{"album": {"id": "MPREb_1"}}]}})

    report = audit_library(rf, lib)
    assert report.covered_artists == 1
    assert report.covered_albums == 1


def test_stale_rule_surfaces_in_audit():
    lib = snapshot(
        artists=[artist("UC1", "Known")],
        tracks=[track("vid_1", artist_browse_id="UC1")],
    )
    rf = rules(
        {
            "Known": {"include": [{"artist": {"id": "UC1"}}]},
            "Bad": {"include": [{"artist": {"id": "UC_GONE"}}]},
        }
    )

    report = audit_library(rf, lib)

    assert len(report.stale_rules) == 1
    assert "UC_GONE" in report.stale_rules[0].message


def test_orphan_tracks_listed_when_no_rule_matches():
    lib = snapshot(
        tracks=[
            track("vid_orphan", "Orphan Song", artist_name="Nobody"),
        ],
    )
    rf = rules({"Other": {"include": [{"track": {"id": "vid_else"}}]}})

    report = audit_library(rf, lib)
    assert len(report.orphan_tracks) == 1
    assert report.orphan_tracks[0].title == "Orphan Song"
    assert report.orphan_tracks[0].video_id == "vid_orphan"


def test_empty_library_reports_zero_coverage_without_errors():
    lib = snapshot(tracks=[])
    rf = rules({"Empty": {"include": [{"artist": {"id": "UC_x"}}]}})

    report = audit_library(rf, lib)
    assert report.total_tracks == 0
    assert report.coverage_track_pct == 0.0
    assert report.orphan_artists == ()
    assert report.orphan_tracks == ()
