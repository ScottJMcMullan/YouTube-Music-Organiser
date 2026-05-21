"""Unit tests for the library-export enrichments in :mod:`ytm_organiser.bootstrap.runner`.

The enrichments — track counts, duplicate-name detection, collab-variant
detection — turn the JSON the LLM sees from a flat list of opaque rows
into something it can navigate without scanning every row manually.
These tests pin down the per-helper behaviour and round-trip the full
``serialise_library`` output for one realistic scenario.
"""

from __future__ import annotations

import json

from ytm_organiser.bootstrap.runner import (
    _collab_segments,
    _count_tracks_by_album,
    _count_tracks_by_artist,
    _detect_collab_variants,
    _detect_same_name_artists,
    serialise_library,
)

from tests.builders import album, artist, snapshot, track


class TestTrackCounts:
    def test_count_tracks_by_artist(self):
        snap = snapshot(
            artists=[artist("UC1"), artist("UC2")],
            tracks=[
                track("vid_1", artist_browse_id="UC1"),
                track("vid_2", artist_browse_id="UC1"),
                track("vid_3", artist_browse_id="UC2"),
                track("vid_orphan", artist_browse_id=None),
            ],
        )
        counts = _count_tracks_by_artist(snap)
        assert counts == {"UC1": 2, "UC2": 1}

    def test_count_tracks_by_album(self):
        snap = snapshot(
            albums=[album("MPREb_1"), album("MPREb_2")],
            tracks=[
                track("vid_1", album_browse_id="MPREb_1"),
                track("vid_2", album_browse_id="MPREb_1"),
                track("vid_3", album_browse_id="MPREb_2"),
                track("vid_no_album", album_browse_id=None),
            ],
        )
        counts = _count_tracks_by_album(snap)
        assert counts == {"MPREb_1": 2, "MPREb_2": 1}


class TestSameNameDetection:
    def test_detects_artists_with_identical_display_names(self):
        # YouTube Music's "Doc & Merle Watson" appears under two browse IDs.
        snap = snapshot(
            artists=[
                artist("UC_doc_1", "Doc & Merle Watson"),
                artist("UC_doc_2", "Doc & Merle Watson"),
                artist("UC_other", "Other Artist"),
            ],
            tracks=[],
        )
        result = _detect_same_name_artists(snap)
        assert result == {
            "UC_doc_1": ["UC_doc_2"],
            "UC_doc_2": ["UC_doc_1"],
        }

    def test_no_collision_returns_empty(self):
        snap = snapshot(
            artists=[artist("UC1", "Solo Act")],
            tracks=[],
        )
        assert _detect_same_name_artists(snap) == {}

    def test_three_way_collision_lists_all_siblings(self):
        snap = snapshot(
            artists=[
                artist("UC1", "Common Name"),
                artist("UC2", "Common Name"),
                artist("UC3", "Common Name"),
            ],
            tracks=[],
        )
        result = _detect_same_name_artists(snap)
        assert sorted(result["UC1"]) == ["UC2", "UC3"]
        assert sorted(result["UC2"]) == ["UC1", "UC3"]
        assert sorted(result["UC3"]) == ["UC1", "UC2"]


class TestCollabSegments:
    def test_splits_on_comma(self):
        assert _collab_segments("Clutch, Jean-Paul Gaster") == ["Clutch", "Jean-Paul Gaster"]

    def test_splits_on_ampersand(self):
        assert _collab_segments("Ensemble Organum & Ahmed Saher") == [
            "Ensemble Organum",
            "Ahmed Saher",
        ]

    def test_splits_on_feat(self):
        assert _collab_segments("Brittany Howard feat. Beyoncé") == [
            "Brittany Howard",
            "Beyoncé",
        ]

    def test_splits_on_and(self):
        assert _collab_segments("Hilltop Hoods and Mystro") == ["Hilltop Hoods", "Mystro"]

    def test_complex_mixed_separators(self):
        assert _collab_segments("Clutch, Jean-Paul Gaster, Tim Sult, and Dan Maines") == [
            "Clutch",
            "Jean-Paul Gaster",
            "Tim Sult",
            "Dan Maines",
        ]

    def test_single_artist_returns_one_segment(self):
        assert _collab_segments("Solo Artist") == ["Solo Artist"]


class TestCollabVariantDetection:
    def test_flags_collab_with_known_parent(self):
        snap = snapshot(
            artists=[
                artist("UC_clutch", "Clutch"),
                artist("UC_collab", "Clutch, Jean-Paul Gaster, Tim Sult, and Dan Maines"),
            ],
            tracks=[],
        )
        result = _detect_collab_variants(snap)
        assert result == {"UC_collab": ["UC_clutch"]}

    def test_multiple_parents_when_multiple_segments_known(self):
        snap = snapshot(
            artists=[
                artist("UC_a", "Hilltop Hoods"),
                artist("UC_b", "Mystro"),
                artist("UC_collab", "Hilltop Hoods and Mystro"),
            ],
            tracks=[],
        )
        result = _detect_collab_variants(snap)
        assert result == {"UC_collab": ["UC_a", "UC_b"]}

    def test_does_not_flag_solo_artist(self):
        snap = snapshot(
            artists=[artist("UC_solo", "Solo Artist")],
            tracks=[],
        )
        assert _detect_collab_variants(snap) == {}

    def test_does_not_invent_parents_when_segment_unknown(self):
        # "Random String" never appears as a standalone artist, so no parent.
        snap = snapshot(
            artists=[artist("UC_x", "Random String, Unknown Other")],
            tracks=[],
        )
        assert _detect_collab_variants(snap) == {}

    def test_substring_alone_does_not_count(self):
        # "Clutchwood" is not "Clutch" as a segment — separator boundaries
        # required.
        snap = snapshot(
            artists=[
                artist("UC_a", "Clutch"),
                artist("UC_b", "Clutchwood"),
            ],
            tracks=[],
        )
        assert _detect_collab_variants(snap) == {}


class TestSerialiseLibrary:
    def test_payload_includes_track_counts_and_metadata(self):
        snap = snapshot(
            artists=[
                artist("UC_a", "The Hu"),
                artist("UC_b", "The Hu"),  # duplicate name
                artist("UC_collab", "The Hu, Joe Bloggs"),  # collab variant
            ],
            albums=[album("MPREb_1", "Gereg")],
            tracks=[
                track("vid_1", artist_browse_id="UC_a", album_browse_id="MPREb_1"),
                track("vid_2", artist_browse_id="UC_a", album_browse_id="MPREb_1"),
                track("vid_3", artist_browse_id="UC_b"),
            ],
        )
        out = json.loads(serialise_library(snap))

        artists_by_id = {row["id"]: row for row in out["artists"]}
        assert artists_by_id["UC_a"]["track_count"] == 2
        assert artists_by_id["UC_b"]["track_count"] == 1
        assert artists_by_id["UC_collab"]["track_count"] == 0

        # Both same-name siblings know about each other.
        assert artists_by_id["UC_a"]["same_name_as"] == ["UC_b"]
        assert artists_by_id["UC_b"]["same_name_as"] == ["UC_a"]
        assert "same_name_as" not in artists_by_id["UC_collab"]

        # Collab flags both parents (UC_a and UC_b share the name "The Hu").
        assert sorted(artists_by_id["UC_collab"]["possible_variant_of"]) == ["UC_a", "UC_b"]
        assert "possible_variant_of" not in artists_by_id["UC_a"]

        # Albums carry track_count too.
        assert out["albums"][0]["track_count"] == 2

    def test_payload_omits_optional_metadata_when_not_applicable(self):
        # No collisions, no collabs → no extra fields.
        snap = snapshot(
            artists=[artist("UC_solo", "Solo")],
            tracks=[track("vid_1", artist_browse_id="UC_solo")],
        )
        out = json.loads(serialise_library(snap))
        row = out["artists"][0]
        assert row["id"] == "UC_solo"
        assert row["track_count"] == 1
        assert "same_name_as" not in row
        assert "possible_variant_of" not in row
