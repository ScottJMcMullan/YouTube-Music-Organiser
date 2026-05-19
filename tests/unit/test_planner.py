"""Unit tests for :mod:`ytm_organiser.planner`.

The planner is pure, so tests construct fixtures inline using the
:mod:`tests.builders` helpers. We focus on behaviour, not on serialisation —
the model validators are tested separately in
:mod:`tests.unit.test_rules_schema`.
"""

from __future__ import annotations

import pytest
from ytm_organiser.errors import PlanError
from ytm_organiser.planner import (
    WARNING_EMPTY_MATCH,
    WARNING_STALE_ID,
    YTM_PLAYLIST_TRACK_LIMIT,
    plan,
)

from tests.builders import (
    album,
    artist,
    remote,
    remote_playlist,
    rules,
    snapshot,
    track,
)


def _hu_library():
    """Return a snapshot with two The Hu tracks across two albums.

    Kept tiny to make assertion failures easy to read.
    """
    the_hu = artist("UC_TheHu", "The Hu")
    gereg = album("MPREb_Gereg", "The Gereg", artist_browse_id="UC_TheHu")
    rumble = album("MPREb_Rumble", "Rumble of Thunder", artist_browse_id="UC_TheHu")
    return snapshot(
        artists=[the_hu],
        albums=[gereg, rumble],
        tracks=[
            track(
                "vid_wolf",
                "Wolf Totem",
                artist_browse_id="UC_TheHu",
                artist_name="The Hu",
                album_browse_id="MPREb_Gereg",
                album_name="The Gereg",
            ),
            track(
                "vid_yuve",
                "Yuve Yuve Yu",
                artist_browse_id="UC_TheHu",
                artist_name="The Hu",
                album_browse_id="MPREb_Gereg",
                album_name="The Gereg",
            ),
            track(
                "vid_black",
                "Black Thunder",
                artist_browse_id="UC_TheHu",
                artist_name="The Hu",
                album_browse_id="MPREb_Rumble",
                album_name="Rumble of Thunder",
            ),
        ],
    )


# --------------------------------------------------------------------------- #
# Basic inclusions                                                            #
# --------------------------------------------------------------------------- #


class TestInclusionRules:
    def test_artist_include_pulls_every_library_track_for_that_artist(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu", "name": "The Hu"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc123")
        [p] = sp.playlists
        assert p.action == "create"
        assert {a.track.video_id for a in p.additions} == {"vid_wolf", "vid_yuve", "vid_black"}
        for addition in p.additions:
            assert len(addition.reasons) == 1
            assert addition.reasons[0].rule_kind == "artist"

    def test_album_include_matches_only_that_album(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"album": {"id": "MPREb_Gereg"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_wolf", "vid_yuve"}

    def test_track_include_matches_exactly_one(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"track": {"id": "vid_wolf"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_wolf"}

    def test_track_with_multiple_matching_rules_records_every_reason(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [
                        {"artist": {"id": "UC_TheHu"}},
                        {"album": {"id": "MPREb_Gereg"}},
                        {"track": {"id": "vid_wolf"}},
                    ],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        wolf = next(a for a in p.additions if a.track.video_id == "vid_wolf")
        kinds = {r.rule_kind for r in wolf.reasons}
        assert kinds == {"artist", "album", "track"}

    def test_same_artist_in_multiple_playlists_appears_in_both(self):
        rf = rules(
            {
                "fm": {
                    "title": "Folk Metal",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                },
                "mm": {
                    "title": "Mongolian Metal",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                },
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        keys = {p.key for p in sp.playlists}
        assert keys == {"fm", "mm"}
        for p in sp.playlists:
            assert len(p.additions) == 3


# --------------------------------------------------------------------------- #
# Exclusion and precedence                                                    #
# --------------------------------------------------------------------------- #


class TestExclusionPrecedence:
    def test_track_level_exclude_removes_just_that_track(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                    "exclude": [{"track": {"id": "vid_wolf"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_yuve", "vid_black"}

    def test_album_level_exclude_removes_all_album_tracks(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                    "exclude": [{"album": {"id": "MPREb_Gereg"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_black"}

    def test_artist_level_exclude_removes_all_artist_tracks(self):
        # The user's library contains a non-Hu track that we explicitly include
        # by ID, plus an artist-include that the artist-exclude cancels.
        library = _hu_library().model_copy(
            update={
                "tracks": (
                    *_hu_library().tracks,
                    track(
                        "vid_other",
                        "Some Other Song",
                        artist_browse_id="UC_Other",
                        artist_name="Other Artist",
                    ),
                ),
                "artists": (*_hu_library().artists, artist("UC_Other")),
            }
        )
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [
                        {"artist": {"id": "UC_TheHu"}},
                        {"track": {"id": "vid_other"}},
                    ],
                    "exclude": [{"artist": {"id": "UC_TheHu"}}],
                }
            }
        )
        sp = plan(rf, library, remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_other"}

    def test_track_include_beats_album_exclude(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [
                        {"album": {"id": "MPREb_Gereg"}},
                        {"track": {"id": "vid_wolf"}},
                    ],
                    "exclude": [{"album": {"id": "MPREb_Gereg"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        # Only the explicit track survives the album-level exclude.
        assert {a.track.video_id for a in p.additions} == {"vid_wolf"}

    def test_album_include_beats_artist_exclude(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [
                        {"artist": {"id": "UC_TheHu"}},
                        {"album": {"id": "MPREb_Gereg"}},
                    ],
                    "exclude": [{"artist": {"id": "UC_TheHu"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert {a.track.video_id for a in p.additions} == {"vid_wolf", "vid_yuve"}

    def test_track_exclude_always_wins(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"track": {"id": "vid_wolf"}}],
                    "exclude": [{"track": {"id": "vid_wolf"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        [p] = sp.playlists
        assert p.additions == ()


# --------------------------------------------------------------------------- #
# Remote state interactions                                                   #
# --------------------------------------------------------------------------- #


class TestRemoteState:
    def test_noop_when_remote_already_matches(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                }
            }
        )
        rs = remote(
            {
                "fm": remote_playlist(
                    "PL123",
                    "FM",
                    entries=[
                        ("vid_wolf", "set_a"),
                        ("vid_yuve", "set_b"),
                        ("vid_black", "set_c"),
                    ],
                ),
            }
        )
        sp = plan(rf, _hu_library(), rs, rules_hash="abc")
        [p] = sp.playlists
        assert p.action == "noop"
        assert p.additions == ()
        assert p.removals == ()
        assert p.existing_playlist_id == "PL123"
        assert sp.has_changes is False

    def test_remote_track_not_in_rules_is_removed_with_correct_reason(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"track": {"id": "vid_wolf"}}],
                }
            }
        )
        rs = remote(
            {
                "fm": remote_playlist(
                    "PL123",
                    "FM",
                    entries=[
                        ("vid_wolf", "set_a"),
                        ("vid_yuve", "set_b"),
                    ],
                ),
            }
        )
        sp = plan(rf, _hu_library(), rs, rules_hash="abc")
        [p] = sp.playlists
        assert p.action == "update"
        assert [r.track.video_id for r in p.removals] == ["vid_yuve"]
        assert p.removals[0].reason == "not_in_rules"
        assert p.removals[0].set_video_id == "set_b"

    def test_remote_track_excluded_by_rule_is_removed_with_excluded_reason(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                    "exclude": [{"track": {"id": "vid_wolf"}}],
                }
            }
        )
        rs = remote(
            {
                "fm": remote_playlist(
                    "PL123",
                    "FM",
                    entries=[
                        ("vid_wolf", "set_a"),
                        ("vid_yuve", "set_b"),
                        ("vid_black", "set_c"),
                    ],
                ),
            }
        )
        sp = plan(rf, _hu_library(), rs, rules_hash="abc")
        [p] = sp.playlists
        assert [r.track.video_id for r in p.removals] == ["vid_wolf"]
        assert p.removals[0].reason == "excluded"

    def test_ghost_track_classified_as_no_longer_in_library(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_TheHu"}}],
                }
            }
        )
        rs = remote(
            {
                "fm": remote_playlist(
                    "PL123",
                    "FM",
                    entries=[
                        ("vid_wolf", "set_a"),
                        ("vid_yuve", "set_b"),
                        ("vid_black", "set_c"),
                        ("vid_deleted", "set_dead"),
                    ],
                    ghost_video_ids={"vid_deleted"},
                ),
            }
        )
        sp = plan(rf, _hu_library(), rs, rules_hash="abc")
        [p] = sp.playlists
        ghost = next(r for r in p.removals if r.track.video_id == "vid_deleted")
        assert ghost.reason == "no_longer_in_library"


# --------------------------------------------------------------------------- #
# Warnings and strict mode                                                    #
# --------------------------------------------------------------------------- #


class TestWarnings:
    def test_stale_rule_id_emits_warning(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_DoesNotExist"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        codes = {w.code for w in sp.warnings}
        assert WARNING_STALE_ID in codes

    def test_include_with_no_library_matches_emits_empty_match_warning(self):
        # Library has The Hu, but rule references an artist not in the library.
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_NotInLibrary"}}],
                }
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        codes = {w.code for w in sp.warnings}
        # Both warnings should fire — stale ID *and* empty match.
        assert WARNING_STALE_ID in codes
        assert WARNING_EMPTY_MATCH in codes

    def test_strict_mode_upgrades_warnings_to_planerror(self):
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_DoesNotExist"}}],
                }
            }
        )
        with pytest.raises(PlanError, match="warning"):
            plan(rf, _hu_library(), remote(), rules_hash="abc", strict=True)


# --------------------------------------------------------------------------- #
# Limits and scope                                                            #
# --------------------------------------------------------------------------- #


class TestLimitsAndScope:
    def test_planner_errors_when_playlist_would_exceed_track_cap(self):
        big_artist = artist("UC_Big")
        many = [
            track(
                f"vid_{i:05d}",
                artist_browse_id="UC_Big",
                artist_name="Big",
            )
            for i in range(YTM_PLAYLIST_TRACK_LIMIT + 1)
        ]
        lib = snapshot(artists=[big_artist], tracks=many)
        rf = rules(
            {
                "fm": {
                    "title": "FM",
                    "include": [{"artist": {"id": "UC_Big"}}],
                }
            }
        )
        with pytest.raises(PlanError, match=str(YTM_PLAYLIST_TRACK_LIMIT)):
            plan(rf, lib, remote(), rules_hash="abc")

    def test_scope_limits_planning_to_named_playlists(self):
        rf = rules(
            {
                "fm": {"title": "FM", "include": [{"artist": {"id": "UC_TheHu"}}]},
                "mm": {"title": "MM", "include": [{"artist": {"id": "UC_TheHu"}}]},
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc", scope=("fm",))
        assert [p.key for p in sp.playlists] == ["fm"]

    def test_scope_with_unknown_key_raises(self):
        rf = rules({"fm": {"title": "FM", "include": [{"artist": {"id": "UC_TheHu"}}]}})
        with pytest.raises(PlanError, match="unknown playlist key"):
            plan(rf, _hu_library(), remote(), rules_hash="abc", scope=("typo",))


# --------------------------------------------------------------------------- #
# Plan-level metadata                                                         #
# --------------------------------------------------------------------------- #


class TestPlanMetadata:
    def test_plan_carries_snapshot_id_and_rules_hash(self):
        rf = rules({"fm": {"title": "FM", "include": [{"track": {"id": "vid_wolf"}}]}})
        sp = plan(rf, _hu_library(), remote(), rules_hash="deadbeef")
        assert sp.library_snapshot_id == "snap-1"
        assert sp.rules_file_hash == "deadbeef"

    def test_total_addition_and_removal_aggregates(self):
        rf = rules(
            {
                "fm": {"title": "FM", "include": [{"artist": {"id": "UC_TheHu"}}]},
                "mm": {"title": "MM", "include": [{"artist": {"id": "UC_TheHu"}}]},
            }
        )
        sp = plan(rf, _hu_library(), remote(), rules_hash="abc")
        assert sp.total_additions == 6  # 3 tracks, 2 playlists
        assert sp.total_removals == 0
