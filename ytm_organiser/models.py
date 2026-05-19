"""Core library and remote-state data models.

The models in this module describe the user's YouTube Music library as
captured by a scan. They are pure data: no I/O, no network, no behaviour.
The :mod:`ytm_organiser.planner` consumes a :class:`LibrarySnapshot` together
with a :class:`RemotePlaylistState` and the rules file to produce a
:class:`~ytm_organiser.planner.SyncPlan`.

Pydantic is used for runtime validation and for clean JSON
serialisation/deserialisation. All identity comparisons are on ID fields
(``video_id``, ``browse_id``); display fields like ``title`` are
informational only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

IdStr = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
"""Non-empty, stripped string used for YouTube Music identifiers."""


class _Frozen(BaseModel):
    """Base for immutable models with strict validation."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        str_strip_whitespace=True,
    )


class Artist(_Frozen):
    """An artist as it appears in the user's YouTube Music library.

    Attributes:
        browse_id: Stable YTM identifier (``UC...`` channel ID, typically).
        name: Display name. Informational only — never used for matching.
    """

    browse_id: IdStr
    name: str


class Album(_Frozen):
    """An album as it appears in the user's library.

    Attributes:
        browse_id: Stable YTM album identifier (``MPREb_...``).
        name: Display title.
        artist_browse_id: ``browse_id`` of the primary artist, if known.
        artist_name: Primary artist display name, if known.
    """

    browse_id: IdStr
    name: str
    artist_browse_id: IdStr | None = None
    artist_name: str | None = None


class Track(_Frozen):
    """A playable track in the user's library.

    ``video_id`` is the only field used for identity. Two tracks with the
    same ``video_id`` are the same track even if every other field differs.

    Attributes:
        video_id: Canonical YouTube video identifier.
        title: Display title.
        artist_browse_id: Browse ID of the primary artist, if resolved.
        artist_name: Display artist name.
        album_browse_id: Browse ID of the album this track belongs to, if any.
        album_name: Display album name.
        duration_s: Duration in seconds; ``None`` when YTM doesn't expose it.
    """

    video_id: IdStr
    title: str
    artist_browse_id: IdStr | None = None
    artist_name: str | None = None
    album_browse_id: IdStr | None = None
    album_name: str | None = None
    duration_s: int | None = Field(default=None, ge=0)


class LibrarySnapshot(_Frozen):
    """An immutable snapshot of the user's library at a point in time.

    Snapshots are written to the SQLite cache on every ``library refresh`` or
    ``sync --refresh``. The planner reads the most recent snapshot, never
    talks to the network itself, and is therefore exhaustively unit-testable
    against captured fixtures.

    Attributes:
        id: UUID for this snapshot; cross-referenced from
            :class:`~ytm_organiser.planner.SyncPlan`.
        fetched_at: Time the scan completed.
        account_hash: Hash of the authenticated user identifier; switching
            accounts forces a new snapshot.
        artists: All artists in the user's library.
        albums: All albums.
        tracks: All tracks.
    """

    id: IdStr
    fetched_at: datetime
    account_hash: IdStr
    artists: tuple[Artist, ...] = ()
    albums: tuple[Album, ...] = ()
    tracks: tuple[Track, ...] = ()

    def tracks_by_artist(self, browse_id: str) -> tuple[Track, ...]:
        """Return every library track whose primary artist matches ``browse_id``."""
        return tuple(t for t in self.tracks if t.artist_browse_id == browse_id)

    def tracks_by_album(self, browse_id: str) -> tuple[Track, ...]:
        """Return every library track that belongs to the given album."""
        return tuple(t for t in self.tracks if t.album_browse_id == browse_id)

    def track_by_id(self, video_id: str) -> Track | None:
        """Look up a track by ``video_id``; return ``None`` if absent.

        Linear scan; fine for libraries up to ~50k tracks. The
        :mod:`ytm_organiser.planner` builds dict indices internally for
        repeated lookups.
        """
        for t in self.tracks:
            if t.video_id == video_id:
                return t
        return None


class RemotePlaylistEntry(_Frozen):
    """A single track entry in a remote (YTM-side) playlist.

    Attributes:
        video_id: Identifies the underlying playable track.
        set_video_id: YTM's per-entry handle, required when removing the
            specific occurrence of this track from this playlist (the same
            ``video_id`` can appear in the same playlist twice with different
            ``set_video_id`` values).
        position: Zero-based index within the playlist.
        title: Display title at the time of the read.
        is_available: ``False`` for region-locked or deleted tracks; YTM
            still surfaces them as ghost entries.
    """

    video_id: IdStr
    set_video_id: IdStr
    position: int = Field(ge=0)
    title: str
    is_available: bool = True


class RemotePlaylist(_Frozen):
    """The current YTM-side state of a playlist managed by us.

    Attributes:
        playlist_id: YTM playlist ID.
        title: Current title on YTM.
        description: Current description.
        entries: Tracks in order. Order matters for dry-run output stability.
    """

    playlist_id: IdStr
    title: str
    description: str = ""
    entries: tuple[RemotePlaylistEntry, ...] = ()


class RemotePlaylistState(_Frozen):
    """The set of remote playlists relevant to a planning run.

    Indexed by the YAML key the user gave each playlist (e.g. ``"folk-metal"``)
    once the keys have been resolved to playlist IDs. Playlists referenced in
    ``rules.yaml`` but not yet created on YTM are absent here — the planner
    will emit a ``create`` action for them.
    """

    by_key: dict[str, RemotePlaylist] = Field(default_factory=dict)

    model_config = ConfigDict(extra="forbid", frozen=True)
