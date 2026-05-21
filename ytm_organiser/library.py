"""Library scanner: turn a live YouTube Music account into a cached snapshot.

Pulls the user's library through :class:`~ytm_organiser.ytm_client.YTMClient`
and persists the result as an immutable
:class:`~ytm_organiser.models.LibrarySnapshot` via
:mod:`ytm_organiser.cache`. The scanner is the *only* component that creates
new snapshots — every other module reads the cache.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ytm_organiser.cache import (
    gc_old_snapshots,
    latest_snapshot_id,
    read_snapshot,
    with_cache_lock,
    write_snapshot,
)
from ytm_organiser.models import Album, Artist, LibrarySnapshot, Track
from ytm_organiser.ytm_client import YTMClient

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "LibraryDiff",
    "compute_library_diff",
    "load_latest_snapshot",
    "refresh_library",
    "scan_library",
]


@dataclass(frozen=True)
class LibraryDiff:
    """The difference between two library snapshots.

    ``added_*`` are entities present in ``fresh`` but absent from
    ``cached``; ``removed_*`` are the reverse. Matching is on the
    appropriate identifier (``browse_id`` for artists/albums,
    ``video_id`` for tracks). Renames without an ID change show up
    in neither list — we don't track them.
    """

    added_artists: tuple[Artist, ...]
    removed_artists: tuple[Artist, ...]
    added_albums: tuple[Album, ...]
    removed_albums: tuple[Album, ...]
    added_tracks: tuple[Track, ...]
    removed_tracks: tuple[Track, ...]

    @property
    def has_changes(self) -> bool:
        """``True`` if any list is non-empty."""
        return any(
            (
                self.added_artists,
                self.removed_artists,
                self.added_albums,
                self.removed_albums,
                self.added_tracks,
                self.removed_tracks,
            )
        )


def compute_library_diff(
    cached: LibrarySnapshot | None,
    fresh: LibrarySnapshot,
) -> LibraryDiff:
    """Return what changed between a cached snapshot and a fresh scan.

    A ``cached`` of ``None`` (no prior snapshot) reports the whole
    fresh snapshot as added. Order within each list follows the order
    they appear in ``fresh`` (for adds) or ``cached`` (for removes) —
    callers that need a different ordering should sort the output.
    """
    if cached is None:
        return LibraryDiff(
            added_artists=fresh.artists,
            removed_artists=(),
            added_albums=fresh.albums,
            removed_albums=(),
            added_tracks=fresh.tracks,
            removed_tracks=(),
        )

    cached_artist_ids = {a.browse_id for a in cached.artists}
    fresh_artist_ids = {a.browse_id for a in fresh.artists}
    cached_album_ids = {a.browse_id for a in cached.albums}
    fresh_album_ids = {a.browse_id for a in fresh.albums}
    cached_track_ids = {t.video_id for t in cached.tracks}
    fresh_track_ids = {t.video_id for t in fresh.tracks}

    return LibraryDiff(
        added_artists=tuple(a for a in fresh.artists if a.browse_id not in cached_artist_ids),
        removed_artists=tuple(a for a in cached.artists if a.browse_id not in fresh_artist_ids),
        added_albums=tuple(a for a in fresh.albums if a.browse_id not in cached_album_ids),
        removed_albums=tuple(a for a in cached.albums if a.browse_id not in fresh_album_ids),
        added_tracks=tuple(t for t in fresh.tracks if t.video_id not in cached_track_ids),
        removed_tracks=tuple(t for t in cached.tracks if t.video_id not in fresh_track_ids),
    )


def scan_library(
    *,
    client: YTMClient | None = None,
    now: datetime | None = None,
) -> LibrarySnapshot:
    """Scan the user's YouTube Music library and return an in-memory snapshot.

    Does **not** write to the cache — that's :func:`refresh_library`. Use
    this directly when you want a fresh snapshot for comparison or audit
    without disturbing the on-disk state.

    Args:
        client: Optional pre-constructed client. Defaults to
            :meth:`YTMClient.from_default_credentials`.
        now: Override for ``fetched_at``; defaults to the current UTC time.

    Returns:
        A new :class:`LibrarySnapshot` with a freshly generated ID.

    Raises:
        ytm_organiser.errors.AuthError: If no token is available.
        ytm_organiser.errors.RateLimitedError: If the scan exhausts retries.
    """
    yc = client or YTMClient.from_default_credentials()
    fetched_at = now or datetime.now(UTC)
    snapshot_id = str(uuid.uuid4())

    return LibrarySnapshot(
        id=snapshot_id,
        fetched_at=fetched_at,
        account_hash=yc.account_hash,
        artists=tuple(yc.fetch_library_artists()),
        albums=tuple(yc.fetch_library_albums()),
        tracks=tuple(yc.fetch_library_songs()),
    )


def refresh_library(
    *,
    client: YTMClient | None = None,
    db_path: Path | None = None,
    now: datetime | None = None,
) -> LibrarySnapshot:
    """Scan the user's YouTube Music library and persist a fresh snapshot.

    Args:
        client: Optional pre-constructed client. Defaults to
            :meth:`YTMClient.from_default_credentials` — handy for tests
            that wire in a fake.
        db_path: Optional cache database path override. Defaults to the
            user's cache directory.
        now: Override for ``fetched_at``; defaults to the current UTC time.

    Returns:
        The freshly persisted snapshot.

    Raises:
        ytm_organiser.errors.AuthError: If no token is available.
        ytm_organiser.errors.RateLimitedError: If the scan exhausts retries.
        ytm_organiser.errors.CacheError: If writing the snapshot fails.
    """
    snapshot = scan_library(client=client, now=now)
    with with_cache_lock():
        write_snapshot(snapshot, db_path)
        gc_old_snapshots(db_path=db_path)
    return snapshot


def load_latest_snapshot(db_path: Path | None = None) -> LibrarySnapshot | None:
    """Return the most recent cached snapshot, or ``None`` when the cache is empty.

    No network calls. Cheap enough to invoke on every command. The caller is
    responsible for prompting the user to run ``library refresh`` if this
    returns ``None``.
    """
    snapshot_id = latest_snapshot_id(db_path)
    if snapshot_id is None:
        return None
    return read_snapshot(snapshot_id, db_path)
