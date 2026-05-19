"""Unit tests for :mod:`ytm_organiser.cache`."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from ytm_organiser.cache import (
    KEEP_SNAPSHOTS,
    CacheLockTimeoutError,
    delete_snapshot,
    dump_snapshot_json,
    gc_old_snapshots,
    init_db,
    latest_snapshot_id,
    list_snapshot_ids,
    read_snapshot,
    schema_version,
    with_cache_lock,
    write_snapshot,
)
from ytm_organiser.errors import CacheError
from ytm_organiser.models import LibrarySnapshot

from tests.builders import album, artist, snapshot, track


@pytest.fixture
def db(tmp_path: Path) -> Path:
    """Return a path to an isolated SQLite database file."""
    target = tmp_path / "library.db"
    init_db(target)
    return target


def _sample(snapshot_id: str = "snap-a", fetched_at: datetime | None = None) -> LibrarySnapshot:
    base = snapshot(
        artists=[artist("UC1", "Hu")],
        albums=[album("MPREb_1", "Gereg", artist_browse_id="UC1")],
        tracks=[
            track(
                "vid_1",
                "Wolf Totem",
                artist_browse_id="UC1",
                artist_name="Hu",
                album_browse_id="MPREb_1",
                album_name="Gereg",
            ),
        ],
        snapshot_id=snapshot_id,
    )
    if fetched_at is not None:
        return base.model_copy(update={"fetched_at": fetched_at})
    return base


class TestWriteRead:
    def test_round_trip(self, db: Path):
        original = _sample("snap-1")
        write_snapshot(original, db)
        loaded = read_snapshot("snap-1", db)
        assert loaded is not None
        assert loaded.id == "snap-1"
        assert loaded.artists == original.artists
        assert loaded.albums == original.albums
        assert loaded.tracks == original.tracks

    def test_missing_snapshot_returns_none(self, db: Path):
        assert read_snapshot("does-not-exist", db) is None

    def test_writing_same_id_replaces(self, db: Path):
        write_snapshot(_sample("snap-1"), db)
        # Replace with a snapshot that has different content.
        replacement = snapshot(
            artists=[artist("UC_NEW")],
            tracks=[track("vid_new", artist_browse_id="UC_NEW")],
            snapshot_id="snap-1",
        )
        write_snapshot(replacement, db)
        loaded = read_snapshot("snap-1", db)
        assert loaded is not None
        assert [t.video_id for t in loaded.tracks] == ["vid_new"]

    def test_latest_snapshot_id_returns_newest(self, db: Path):
        write_snapshot(_sample("old", fetched_at=datetime(2026, 1, 1, tzinfo=UTC)), db)
        write_snapshot(_sample("new", fetched_at=datetime(2026, 5, 1, tzinfo=UTC)), db)
        assert latest_snapshot_id(db) == "new"

    def test_latest_snapshot_id_none_on_empty_db(self, db: Path):
        assert latest_snapshot_id(db) is None


class TestGC:
    def test_keeps_most_recent_n(self, db: Path):
        for i in range(KEEP_SNAPSHOTS + 2):
            write_snapshot(
                _sample(f"snap-{i}", fetched_at=datetime(2026, 1, 1 + i, tzinfo=UTC)),
                db,
            )
        deleted = gc_old_snapshots(keep=KEEP_SNAPSHOTS, db_path=db)
        remaining = list_snapshot_ids(db)
        assert len(remaining) == KEEP_SNAPSHOTS
        assert len(deleted) == 2
        # The deleted ones must all be older than the kept ones.
        assert set(deleted).isdisjoint(remaining)

    def test_delete_snapshot_cascades_to_children(self, db: Path):
        write_snapshot(_sample("snap-x"), db)
        assert delete_snapshot("snap-x", db) is True
        # If FK cascade worked, reading again returns nothing.
        assert read_snapshot("snap-x", db) is None

    def test_delete_returns_false_when_no_row(self, db: Path):
        assert delete_snapshot("nope", db) is False


class TestSchema:
    def test_init_db_is_idempotent(self, db: Path):
        init_db(db)
        init_db(db)
        assert schema_version(db) >= 1


class TestLock:
    def test_lock_blocks_concurrent_acquire(self, tmp_path: Path):
        lock_file = tmp_path / "test.lock"

        def _try_reentrant() -> None:
            """Try to acquire the already-held lock; must raise."""
            with with_cache_lock(timeout=0.1, path=lock_file):
                pass

        with with_cache_lock(timeout=1, path=lock_file), pytest.raises(CacheLockTimeoutError):
            _try_reentrant()


class TestDumpJson:
    def test_round_trip_for_bootstrap(self, db: Path):
        write_snapshot(_sample("snap-j"), db)
        out = dump_snapshot_json("snap-j", db)
        assert '"video_id":"vid_1"' in out
        assert '"id":"snap-j"' in out

    def test_missing_snapshot_raises(self, db: Path):
        with pytest.raises(CacheError):
            dump_snapshot_json("missing", db)
