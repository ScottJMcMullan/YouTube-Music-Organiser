"""Test-only builders that construct in-memory model instances tersely.

Tests in this package consume the planner with hand-built snapshots and
rules. These helpers keep the test bodies focused on the behaviour under
test rather than on plumbing field values.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ytm_organiser.models import (
    Album,
    Artist,
    LibrarySnapshot,
    RemotePlaylist,
    RemotePlaylistEntry,
    RemotePlaylistState,
    Track,
)
from ytm_organiser.rules.schema import RulesFile


def artist(browse_id: str, name: str | None = None) -> Artist:
    """Return an :class:`Artist` with optional defaulted name."""
    return Artist(browse_id=browse_id, name=name or browse_id)


def album(
    browse_id: str,
    name: str | None = None,
    artist_browse_id: str | None = None,
) -> Album:
    """Return an :class:`Album` with optional defaulted fields."""
    return Album(
        browse_id=browse_id,
        name=name or browse_id,
        artist_browse_id=artist_browse_id,
        artist_name=None,
    )


def track(
    video_id: str,
    title: str | None = None,
    *,
    artist_browse_id: str | None = None,
    artist_name: str | None = None,
    album_browse_id: str | None = None,
    album_name: str | None = None,
) -> Track:
    """Return a :class:`Track` with optional defaulted fields."""
    return Track(
        video_id=video_id,
        title=title or video_id,
        artist_browse_id=artist_browse_id,
        artist_name=artist_name,
        album_browse_id=album_browse_id,
        album_name=album_name,
    )


def snapshot(
    *,
    artists: list[Artist] | None = None,
    albums: list[Album] | None = None,
    tracks: list[Track],
    snapshot_id: str = "snap-1",
    account_hash: str = "acct-1",
) -> LibrarySnapshot:
    """Build a :class:`LibrarySnapshot` from lists of entities."""
    return LibrarySnapshot(
        id=snapshot_id,
        fetched_at=datetime(2026, 5, 14, 19, 34, tzinfo=UTC),
        account_hash=account_hash,
        artists=tuple(artists or []),
        albums=tuple(albums or []),
        tracks=tuple(tracks),
    )


def remote_playlist(
    playlist_id: str,
    title: str,
    *,
    entries: list[tuple[str, str]] | None = None,
    ghost_video_ids: set[str] | None = None,
) -> RemotePlaylist:
    """Build a :class:`RemotePlaylist` from ``[(video_id, set_video_id), ...]``."""
    ghosts = ghost_video_ids or set()
    return RemotePlaylist(
        playlist_id=playlist_id,
        title=title,
        entries=tuple(
            RemotePlaylistEntry(
                video_id=video_id,
                set_video_id=set_video_id,
                position=index,
                title=video_id,
                is_available=video_id not in ghosts,
            )
            for index, (video_id, set_video_id) in enumerate(entries or [])
        ),
    )


def remote(by_key: dict[str, RemotePlaylist] | None = None) -> RemotePlaylistState:
    """Build a :class:`RemotePlaylistState` from ``{key: RemotePlaylist}``."""
    return RemotePlaylistState(by_key=by_key or {})


def rules(playlists: dict[str, dict[str, Any]]) -> RulesFile:
    """Build a :class:`RulesFile` from a compact dict.

    Each entry under ``include``/``exclude`` is the literal YAML shape:
    ``[{"artist": {"id": "UC1"}}, {"track": {"id": "vid_x"}}]``.
    """
    return RulesFile.model_validate(
        {
            "version": 1,
            "playlists": playlists,
        }
    )
