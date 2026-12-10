"""Unit tests for ID normalisation in :mod:`ytm_organiser.ytm_client`.

The client tests run against :class:`FakeYTMusic`, which returns canned
raw payloads in the shapes ytmusicapi produces. Backoff is patched to zero
so retries don't sleep.
"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from typing import Any, cast

import pytest
from ytm_organiser import auth, ytm_client
from ytm_organiser.errors import AuthError, YTMClientError
from ytm_organiser.models import Artist
from ytm_organiser.paths import auth_token_path, browser_token_path
from ytm_organiser.ytm_client import (
    YTMClient,
    _account_hash_from_payload,
    _is_retryable,
    _normalise_artist_id,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # The mismatch the bug fix targets: bare channel IDs (returned by
        # ytmusicapi from track-level `artists[].id`) become MPLAUC.
        ("UCFNxG4_kXlI7BvjNvVL_hVA", "MPLAUCFNxG4_kXlI7BvjNvVL_hVA"),
        ("UCHEdEk00phCybcsq05cOfqg", "MPLAUCHEdEk00phCybcsq05cOfqg"),
        # Already in the canonical form — passes through unchanged.
        ("MPLAUCFNxG4_kXlI7BvjNvVL_hVA", "MPLAUCFNxG4_kXlI7BvjNvVL_hVA"),
        # Whitespace gets trimmed.
        ("  UCabc123  ", "MPLAUCabc123"),
        # Empty / None / blank — drop the field.
        (None, None),
        ("", None),
        ("   ", None),
        # Unknown prefixes are left alone — we don't fabricate IDs.
        ("FCabcdef", "FCabcdef"),
    ],
)
def test_normalise_artist_id(raw: object, expected: str | None) -> None:
    assert _normalise_artist_id(raw) == expected


class FakeYTMusic:
    """Stands in for :class:`ytmusicapi.YTMusic`, returning canned raw payloads."""

    def __init__(self, **responses: object) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, object]]] = []

    def __getattr__(self, name: str) -> Any:
        def _method(**kwargs: object) -> object:
            self.calls.append((name, kwargs))
            response = self.responses.get(name)
            if isinstance(response, BaseException):
                raise response
            if callable(response):
                return response()
            return response

        return _method


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ytm_client, "_BACKOFF_BASE_SECONDS", 0)
    monkeypatch.setattr(ytm_client, "_BACKOFF_CAP_SECONDS", 0)


def _client(**responses: object) -> tuple[YTMClient, FakeYTMusic]:
    ytm = FakeYTMusic(**responses)
    return YTMClient(ytm=cast(Any, ytm), account_hash="acct"), ytm


class TestLibraryReads:
    def test_artists_are_normalised_and_blank_ids_dropped(self):
        client, _ = _client(
            get_library_artists=[
                {"browseId": "UCabc", "artist": "The Hu"},
                {"browseId": None, "artist": "Ghost"},
            ]
        )
        assert client.fetch_library_artists() == [Artist(browse_id="MPLAUCabc", name="The Hu")]

    def test_albums_take_the_primary_artist(self):
        client, _ = _client(
            get_library_albums=[
                {
                    "browseId": "MPREb_1",
                    "title": "The Gereg",
                    "artists": [{"id": "UCabc", "name": "The Hu"}, {"id": "UCdef"}],
                },
                {"browseId": "MPREb_2", "title": "No Artist"},
                {"title": "No ID"},
            ]
        )
        albums = client.fetch_library_albums()
        assert [a.browse_id for a in albums] == ["MPREb_1", "MPREb_2"]
        assert albums[0].artist_browse_id == "MPLAUCabc"
        assert albums[0].artist_name == "The Hu"
        assert albums[1].artist_browse_id is None
        assert albums[1].artist_name is None

    def test_songs_carry_album_and_duration(self):
        client, ytm = _client(
            get_library_songs=[
                {
                    "videoId": "vid_1",
                    "title": "Wolf Totem",
                    "artists": [{"id": "UCabc", "name": "The Hu"}],
                    "album": {"id": "MPREb_1", "name": "The Gereg"},
                    "duration_seconds": 300,
                },
                {"videoId": "vid_2", "title": "Bare"},
                {"title": "No ID"},
            ]
        )
        songs = client.fetch_library_songs(limit=10)
        assert ytm.calls == [("get_library_songs", {"limit": 10})]
        assert songs[0].album_browse_id == "MPREb_1"
        assert songs[0].album_name == "The Gereg"
        assert songs[0].duration_s == 300
        assert songs[1].artist_browse_id is None
        assert songs[1].album_browse_id is None
        assert songs[1].duration_s is None


class TestPlaylistReads:
    def test_library_playlists_skip_entries_without_ids(self):
        client, _ = _client(
            get_library_playlists=[
                {"playlistId": "PL1", "title": "Folk Metal"},
                {"title": "Liked Music"},
            ]
        )
        assert client.fetch_library_playlists() == [("PL1", "Folk Metal")]

    def test_playlist_entries_need_both_ids(self):
        client, _ = _client(
            get_playlist={
                "id": "PL1",
                "title": "Folk Metal",
                "description": None,
                "tracks": [
                    {"videoId": "vid_1", "setVideoId": "s1", "title": "A"},
                    {"videoId": "vid_2", "setVideoId": "s2", "isAvailable": False},
                    {"videoId": "vid_3"},
                ],
            }
        )
        playlist = client.fetch_playlist("PL1")
        assert playlist.description == ""
        assert [(e.video_id, e.position, e.is_available) for e in playlist.entries] == [
            ("vid_1", 0, True),
            ("vid_2", 1, False),
        ]


class TestPlaylistWrites:
    def test_create_playlist_reads_id_from_dict(self):
        client, ytm = _client(create_playlist={"playlistId": "PL_NEW"})
        playlist_id = client.create_playlist(
            title="Folk Metal", description="auto", privacy="PRIVATE", video_ids=["vid_1"]
        )
        assert playlist_id == "PL_NEW"
        assert ytm.calls[0][1]["video_ids"] == ["vid_1"]

    def test_create_playlist_accepts_bare_string(self):
        client, ytm = _client(create_playlist="PL_STR")
        assert client.create_playlist(title="T", description="", privacy="PRIVATE") == "PL_STR"
        assert ytm.calls[0][1]["video_ids"] is None

    def test_add_and_remove_skip_empty_batches(self):
        client, ytm = _client()
        assert client.add_playlist_items("PL1", []).succeeded_video_ids == ()
        assert client.remove_playlist_items("PL1", []).succeeded_video_ids == ()
        assert ytm.calls == []

    def test_add_playlist_items_success(self):
        client, ytm = _client(add_playlist_items={"status": "STATUS_SUCCEEDED"})
        result = client.add_playlist_items("PL1", ["vid_1", "vid_2"])
        assert result.succeeded_video_ids == ("vid_1", "vid_2")
        assert ytm.calls[0][1] == {
            "playlistId": "PL1",
            "videoIds": ["vid_1", "vid_2"],
            "duplicates": False,
        }

    def test_add_playlist_items_failure_marks_whole_batch(self):
        client, _ = _client(add_playlist_items=ValueError("bad request"))
        result = client.add_playlist_items("PL1", ["vid_1", "vid_2"])
        assert result.succeeded_video_ids == ()
        assert set(result.failed) == {"vid_1", "vid_2"}
        assert "bad request" in result.failed["vid_1"]

    def test_remove_playlist_items_sends_set_video_ids(self):
        client, ytm = _client(remove_playlist_items="STATUS_SUCCEEDED")
        result = client.remove_playlist_items("PL1", [("vid_1", "s1")])
        assert result.succeeded_video_ids == ("vid_1",)
        assert ytm.calls[0][1]["videos"] == [{"videoId": "vid_1", "setVideoId": "s1"}]

    def test_remove_playlist_items_failure_marks_whole_batch(self):
        client, _ = _client(remove_playlist_items=ValueError("bad request"))
        result = client.remove_playlist_items("PL1", [("vid_1", "s1"), ("vid_2", "s2")])
        assert result.succeeded_video_ids == ()
        assert set(result.failed) == {"vid_1", "vid_2"}


class TestCall:
    def test_retries_a_transient_error_then_succeeds(self):
        outcomes: list[object] = [ConnectionError("reset"), [{"playlistId": "PL1"}]]

        def _flaky() -> object:
            outcome = outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        client, _ = _client(get_library_playlists=_flaky)
        assert client.fetch_library_playlists() == [("PL1", "")]

    def test_errors_surface_as_client_errors(self):
        client, _ = _client(get_library_artists=ValueError("schema changed"))
        with pytest.raises(YTMClientError, match="schema changed"):
            client.fetch_library_artists()


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (ConnectionError("reset"), True),
        (TimeoutError("slow"), True),
        (AuthError("expired"), False),
        (ValueError("bad"), False),
    ],
)
def test_is_retryable(exc: BaseException, expected: bool) -> None:
    assert _is_retryable(exc) is expected


class TestAccountHash:
    def test_prefers_refresh_token(self):
        a = _account_hash_from_payload({"refresh_token": "r", "access_token": "a"})
        b = _account_hash_from_payload({"refresh_token": "r", "access_token": "other"})
        assert a == b
        assert len(a) == 16

    def test_falls_back_to_cookie(self):
        assert _account_hash_from_payload({"cookie": "x"}) == _account_hash_from_payload(
            {"Cookie": "x"}
        )

    def test_non_string_seed_is_stringified(self):
        assert _account_hash_from_payload({"access_token": 123}) == _account_hash_from_payload(
            {"access_token": "123"}
        )


class TestFromDefaultCredentials:
    @pytest.fixture
    def fake_ytmusicapi(self, monkeypatch: pytest.MonkeyPatch) -> list[tuple[object, ...]]:
        built: list[tuple[object, ...]] = []

        class _YTMusic:
            def __init__(self, path: str, oauth_credentials: object = None) -> None:
                built.append((path, oauth_credentials))

        monkeypatch.setitem(sys.modules, "ytmusicapi", SimpleNamespace(YTMusic=_YTMusic))
        monkeypatch.setattr(auth, "build_oauth_client", lambda: "oauth-client")
        return built

    def test_no_credentials_raises(self, fake_ytmusicapi):
        with pytest.raises(AuthError, match="no credentials found"):
            YTMClient.from_default_credentials()

    def test_browser_credentials(self, fake_ytmusicapi):
        browser_token_path().write_text(json.dumps({"cookie": "SID=1"}))
        client = YTMClient.from_default_token()
        assert fake_ytmusicapi == [(str(browser_token_path()), None)]
        assert client.account_hash == _account_hash_from_payload({"cookie": "SID=1"})

    def test_explicit_oauth_path(self, fake_ytmusicapi):
        auth_token_path().write_text(json.dumps({"refresh_token": "r"}))
        YTMClient.from_default_credentials(token_path=auth_token_path())
        assert fake_ytmusicapi == [(str(auth_token_path()), "oauth-client")]

    def test_file_vanishing_after_detection_raises(self, fake_ytmusicapi, tmp_path):
        with pytest.raises(AuthError, match="disappeared"):
            YTMClient.from_default_credentials(token_path=tmp_path / "oauth.json")
