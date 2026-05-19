"""Library scanner: turn a live YouTube Music account into a cached snapshot.

Pulls the user's library through :class:`~ytm_organiser.ytm_client.YTMClient`
and persists the result as an immutable
:class:`~ytm_organiser.models.LibrarySnapshot` via
:mod:`ytm_organiser.cache`. The scanner is the *only* component that creates
new snapshots — every other module reads the cache.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ytm_organiser.cache import (
    gc_old_snapshots,
    latest_snapshot_id,
    read_snapshot,
    with_cache_lock,
    write_snapshot,
)
from ytm_organiser.models import LibrarySnapshot
from ytm_organiser.ytm_client import YTMClient

if TYPE_CHECKING:
    from pathlib import Path

__all__ = ["load_latest_snapshot", "refresh_library"]


def refresh_library(
    *,
    client: YTMClient | None = None,
    db_path: Path | None = None,
    now: datetime | None = None,
) -> LibrarySnapshot:
    """Scan the user's YouTube Music library and persist a fresh snapshot.

    Args:
        client: Optional pre-constructed client. Defaults to
            :meth:`YTMClient.from_default_token` — handy for tests that
            wire in a fake.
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
    yc = client or YTMClient.from_default_token()
    fetched_at = now or datetime.now(UTC)
    snapshot_id = str(uuid.uuid4())

    artists = tuple(yc.fetch_library_artists())
    albums = tuple(yc.fetch_library_albums())
    tracks = tuple(yc.fetch_library_songs())

    snapshot = LibrarySnapshot(
        id=snapshot_id,
        fetched_at=fetched_at,
        account_hash=yc.account_hash,
        artists=artists,
        albums=albums,
        tracks=tracks,
    )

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
