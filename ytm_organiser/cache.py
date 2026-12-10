"""SQLite-backed library snapshot cache.

Stores immutable :class:`~ytm_organiser.models.LibrarySnapshot` instances so
that planner runs and dry-run iteration don't need to re-scan the user's
YouTube Music library every time. A new snapshot is written on every
``library refresh`` and ``sync --refresh``; the planner always reads the
most recent one. Old snapshots are garbage-collected to the last three.

Concurrency
-----------
Every operation that opens the database first acquires a file lock
(:func:`ytm_organiser.paths.lock_path`) via :mod:`filelock`. SQLite itself
serialises writers, but the file lock blocks at the *application* layer so
two concurrent ``sync`` runs can't read inconsistent state mid-flight or
race over inflight checkpoints.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from filelock import FileLock, Timeout

from ytm_organiser.errors import CacheError
from ytm_organiser.models import (
    Album,
    Artist,
    LibrarySnapshot,
    Track,
)
from ytm_organiser.paths import library_db_path, lock_path

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = [
    "CacheLockTimeoutError",
    "delete_snapshot",
    "gc_old_snapshots",
    "init_db",
    "latest_snapshot_id",
    "list_snapshot_ids",
    "read_snapshot",
    "with_cache_lock",
    "write_snapshot",
]

DEFAULT_LOCK_TIMEOUT_SECONDS = 30.0
"""Default timeout for the cache file lock; long enough for a refresh, not forever."""

KEEP_SNAPSHOTS = 3
"""How many recent snapshots to retain after :func:`gc_old_snapshots`."""

_SCHEMA_VERSION = 1


class CacheLockTimeoutError(CacheError):
    """Another process is holding the cache lock."""


@contextmanager
def with_cache_lock(
    *,
    timeout: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    path: Path | None = None,
) -> Iterator[None]:
    """Acquire the cross-process cache lock for the duration of the ``with`` block.

    Args:
        timeout: Seconds to wait before giving up. Raises
            :class:`CacheLockTimeoutError` on expiry.
        path: Optional override of the lock file path; intended for tests.

    Yields:
        Nothing; the lock is held for the duration of the context.

    Raises:
        CacheLockTimeoutError: If the lock is not acquired within ``timeout``.
    """
    resolved = path or lock_path()
    lock = FileLock(str(resolved), timeout=timeout)
    try:
        with lock:
            yield
    except Timeout as exc:
        msg = (
            f"another ytm-organiser process is holding the cache lock "
            f"(timeout after {timeout:.0f}s). Wait for it to finish, or remove "
            f"{resolved} if you're sure no other run is active."
        )
        raise CacheLockTimeoutError(msg) from exc


@contextmanager
def _connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open the SQLite database with pragmas set, and close it on exit."""
    target = db_path or library_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), isolation_level=None, detect_types=sqlite3.PARSE_DECLTYPES)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
    finally:
        conn.close()


_SCHEMA_DDL = """
    CREATE TABLE IF NOT EXISTS schema_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS snapshots (
        id            TEXT PRIMARY KEY,
        fetched_at    TEXT NOT NULL,
        account_hash  TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS artists (
        snapshot_id  TEXT NOT NULL,
        browse_id    TEXT NOT NULL,
        name         TEXT NOT NULL,
        PRIMARY KEY (snapshot_id, browse_id),
        FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS albums (
        snapshot_id        TEXT NOT NULL,
        browse_id          TEXT NOT NULL,
        name               TEXT NOT NULL,
        artist_browse_id   TEXT,
        artist_name        TEXT,
        PRIMARY KEY (snapshot_id, browse_id),
        FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS tracks (
        snapshot_id        TEXT NOT NULL,
        video_id           TEXT NOT NULL,
        title              TEXT NOT NULL,
        artist_browse_id   TEXT,
        artist_name        TEXT,
        album_browse_id    TEXT,
        album_name         TEXT,
        duration_s         INTEGER,
        PRIMARY KEY (snapshot_id, video_id),
        FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
    );

    CREATE INDEX IF NOT EXISTS tracks_by_artist
        ON tracks(snapshot_id, artist_browse_id);
    CREATE INDEX IF NOT EXISTS tracks_by_album
        ON tracks(snapshot_id, album_browse_id);

    CREATE TABLE IF NOT EXISTS playlists_remote (
        snapshot_id   TEXT NOT NULL,
        playlist_id   TEXT NOT NULL,
        title         TEXT NOT NULL,
        description   TEXT,
        etag          TEXT,
        PRIMARY KEY (snapshot_id, playlist_id),
        FOREIGN KEY (snapshot_id) REFERENCES snapshots(id) ON DELETE CASCADE
    );
"""


def init_db(db_path: Path | None = None) -> None:
    """Create the cache schema if it does not already exist.

    Idempotent. Safe to call on every command invocation.
    """
    with _connect(db_path) as conn:
        conn.executescript(_SCHEMA_DDL)
        conn.execute(
            "INSERT OR IGNORE INTO schema_meta (key, value) VALUES (?, ?)",
            ("version", str(_SCHEMA_VERSION)),
        )


def write_snapshot(snapshot: LibrarySnapshot, db_path: Path | None = None) -> None:
    """Persist a snapshot to the cache.

    Insert is transactional: either the whole snapshot lands or nothing does.
    The caller must already hold the cache lock; :func:`write_snapshot` does
    not acquire it on your behalf so the same lock can wrap a refresh that
    also writes the remote playlists table elsewhere.
    """
    init_db(db_path)
    with _connect(db_path) as conn:
        try:
            conn.execute("BEGIN")
            conn.execute(
                "INSERT OR REPLACE INTO snapshots (id, fetched_at, account_hash) VALUES (?, ?, ?)",
                (snapshot.id, snapshot.fetched_at.isoformat(), snapshot.account_hash),
            )
            conn.executemany(
                "INSERT INTO artists (snapshot_id, browse_id, name) VALUES (?, ?, ?)",
                ((snapshot.id, a.browse_id, a.name) for a in snapshot.artists),
            )
            conn.executemany(
                "INSERT INTO albums "
                "(snapshot_id, browse_id, name, artist_browse_id, artist_name) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    (snapshot.id, a.browse_id, a.name, a.artist_browse_id, a.artist_name)
                    for a in snapshot.albums
                ),
            )
            conn.executemany(
                "INSERT INTO tracks "
                "(snapshot_id, video_id, title, artist_browse_id, artist_name, "
                "album_browse_id, album_name, duration_s) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        snapshot.id,
                        t.video_id,
                        t.title,
                        t.artist_browse_id,
                        t.artist_name,
                        t.album_browse_id,
                        t.album_name,
                        t.duration_s,
                    )
                    for t in snapshot.tracks
                ),
            )
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            conn.execute("ROLLBACK")
            raise CacheError(f"failed to write snapshot {snapshot.id}: {exc}") from exc


def latest_snapshot_id(db_path: Path | None = None) -> str | None:
    """Return the ID of the most recent snapshot, or ``None`` if the cache is empty."""
    init_db(db_path)
    with _connect(db_path) as conn:
        row = conn.execute("SELECT id FROM snapshots ORDER BY fetched_at DESC LIMIT 1").fetchone()
    return None if row is None else str(row["id"])


def list_snapshot_ids(db_path: Path | None = None) -> list[str]:
    """Return all snapshot IDs, newest first."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT id FROM snapshots ORDER BY fetched_at DESC").fetchall()
    return [str(r["id"]) for r in rows]


def read_snapshot(snapshot_id: str, db_path: Path | None = None) -> LibrarySnapshot | None:
    """Read a snapshot by ID, returning ``None`` if no such snapshot exists."""
    init_db(db_path)
    with _connect(db_path) as conn:
        meta = conn.execute(
            "SELECT fetched_at, account_hash FROM snapshots WHERE id = ?",
            (snapshot_id,),
        ).fetchone()
        if meta is None:
            return None
        artists = tuple(
            Artist(browse_id=r["browse_id"], name=r["name"])
            for r in conn.execute(
                "SELECT browse_id, name FROM artists WHERE snapshot_id = ? ORDER BY browse_id",
                (snapshot_id,),
            )
        )
        albums = tuple(
            Album(
                browse_id=r["browse_id"],
                name=r["name"],
                artist_browse_id=r["artist_browse_id"],
                artist_name=r["artist_name"],
            )
            for r in conn.execute(
                "SELECT browse_id, name, artist_browse_id, artist_name "
                "FROM albums WHERE snapshot_id = ? ORDER BY browse_id",
                (snapshot_id,),
            )
        )
        tracks = tuple(
            Track(
                video_id=r["video_id"],
                title=r["title"],
                artist_browse_id=r["artist_browse_id"],
                artist_name=r["artist_name"],
                album_browse_id=r["album_browse_id"],
                album_name=r["album_name"],
                duration_s=r["duration_s"],
            )
            for r in conn.execute(
                "SELECT video_id, title, artist_browse_id, artist_name, "
                "album_browse_id, album_name, duration_s "
                "FROM tracks WHERE snapshot_id = ? ORDER BY video_id",
                (snapshot_id,),
            )
        )
    return LibrarySnapshot(
        id=snapshot_id,
        fetched_at=datetime.fromisoformat(meta["fetched_at"]),
        account_hash=meta["account_hash"],
        artists=artists,
        albums=albums,
        tracks=tracks,
    )


def delete_snapshot(snapshot_id: str, db_path: Path | None = None) -> bool:
    """Delete a snapshot. Return ``True`` if a row was removed."""
    init_db(db_path)
    with _connect(db_path) as conn:
        cursor = conn.execute("DELETE FROM snapshots WHERE id = ?", (snapshot_id,))
        return cursor.rowcount > 0


def gc_old_snapshots(
    *,
    keep: int = KEEP_SNAPSHOTS,
    db_path: Path | None = None,
) -> list[str]:
    """Delete all but the most recent ``keep`` snapshots.

    Returns the list of deleted snapshot IDs (newest-first order is preserved
    in the kept set; deleted ones are returned oldest-first).
    """
    ids = list_snapshot_ids(db_path)
    to_delete = ids[keep:]
    for snapshot_id in to_delete:
        delete_snapshot(snapshot_id, db_path)
    return to_delete


def _coerce_meta(rows: Iterable[sqlite3.Row]) -> dict[str, str]:
    """Convert a ``schema_meta`` rowset into a plain dict. Used by callers needing metadata."""
    return {row["key"]: row["value"] for row in rows}


def schema_version(db_path: Path | None = None) -> int:
    """Return the schema version recorded in the cache. Defaults to ``0`` on a fresh DB."""
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM schema_meta").fetchall()
    meta = _coerce_meta(rows)
    return int(meta.get("version", "0"))


def dump_snapshot_json(snapshot_id: str, db_path: Path | None = None) -> str:
    """Return a snapshot as a compact JSON string. Useful for the bootstrap prompt."""
    snap = read_snapshot(snapshot_id, db_path)
    if snap is None:
        msg = f"snapshot {snapshot_id!r} not found"
        raise CacheError(msg)
    return json.dumps(snap.model_dump(mode="json"), separators=(",", ":"), default=str)
