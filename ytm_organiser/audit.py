"""Audit a library snapshot against a rules file.

The audit answers two questions:

1. **What library entities are claimed by no rule?** Useful to spot music
   you've added but forgotten to organise — surfaced as "orphan artists",
   "orphan albums" and (optionally) "orphan tracks".
2. **What rule entries reference IDs that aren't in the library snapshot?**
   The same `stale_id` warnings the planner emits during a sync, but
   surfaced as their own listing so they don't get lost in a noisy diff.

The implementation is pure and reuses the planner: it plans against an
empty :class:`~ytm_organiser.models.RemotePlaylistState` so the union of
all ``additions`` across all playlists is exactly the set of tracks the
rules claim. No I/O lives here — the caller passes already-loaded rules
and library snapshot.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ytm_organiser.models import RemotePlaylistState
from ytm_organiser.planner import WARNING_STALE_ID, plan

if TYPE_CHECKING:
    from ytm_organiser.models import LibrarySnapshot, Track
    from ytm_organiser.planner import PlanWarning
    from ytm_organiser.rules.schema import RulesFile

__all__ = ["AuditReport", "EntityCoverage", "TrackRef", "audit_library"]


@dataclass(frozen=True)
class EntityCoverage:
    """Coverage of a single library entity (artist or album).

    Attributes:
        entity_id: Browse ID (artist) or album browse ID.
        name: Display name.
        library_tracks: Number of tracks the user has in their library
            for this entity.
        covered_tracks: Of those, how many are claimed by ≥1 rule.
    """

    entity_id: str
    name: str
    library_tracks: int
    covered_tracks: int

    @property
    def coverage_ratio(self) -> float:
        """Fraction of library tracks claimed by rules; ``0.0`` if empty."""
        if self.library_tracks == 0:
            return 0.0
        return self.covered_tracks / self.library_tracks

    @property
    def is_orphan(self) -> bool:
        """No tracks claimed by any rule (and ≥1 in library)."""
        return self.covered_tracks == 0 and self.library_tracks > 0


@dataclass(frozen=True)
class TrackRef:
    """Lightweight reference to a library track for audit output."""

    video_id: str
    title: str
    artist: str | None
    album: str | None


@dataclass(frozen=True)
class AuditReport:
    """Output of :func:`audit_library`."""

    snapshot_id: str
    total_artists: int
    total_albums: int
    total_tracks: int

    covered_artists: int
    covered_albums: int
    covered_tracks: int

    orphan_artists: tuple[EntityCoverage, ...]
    orphan_albums: tuple[EntityCoverage, ...]
    orphan_tracks: tuple[TrackRef, ...]

    stale_rules: tuple[PlanWarning, ...]

    @property
    def coverage_track_pct(self) -> float:
        """Percentage of tracks claimed by ≥1 rule."""
        return (self.covered_tracks / self.total_tracks * 100) if self.total_tracks else 0.0

    @property
    def coverage_artist_pct(self) -> float:
        """Percentage of artists with ≥1 claimed track."""
        return (self.covered_artists / self.total_artists * 100) if self.total_artists else 0.0

    @property
    def coverage_album_pct(self) -> float:
        """Percentage of albums with ≥1 claimed track."""
        return (self.covered_albums / self.total_albums * 100) if self.total_albums else 0.0


def audit_library(rules: RulesFile, library: LibrarySnapshot) -> AuditReport:
    """Compute coverage of ``library`` by ``rules``.

    Runs the planner against an empty remote state — the resulting
    additions across all playlists is the set of tracks the rules claim.
    Aggregates per-artist and per-album coverage from that set.
    """
    sync_plan = plan(
        rules,
        library,
        RemotePlaylistState(),
        rules_hash="audit",
        strict=False,
    )

    claimed_video_ids: set[str] = set()
    for playlist_plan in sync_plan.playlists:
        for addition in playlist_plan.additions:
            claimed_video_ids.add(addition.track.video_id)

    tracks_by_artist: dict[str, list[Track]] = defaultdict(list)
    tracks_by_album: dict[str, list[Track]] = defaultdict(list)
    for track in library.tracks:
        if track.artist_browse_id is not None:
            tracks_by_artist[track.artist_browse_id].append(track)
        if track.album_browse_id is not None:
            tracks_by_album[track.album_browse_id].append(track)

    artist_coverage = [
        EntityCoverage(
            entity_id=artist.browse_id,
            name=artist.name,
            library_tracks=len(tracks_by_artist.get(artist.browse_id, [])),
            covered_tracks=sum(
                1
                for track in tracks_by_artist.get(artist.browse_id, [])
                if track.video_id in claimed_video_ids
            ),
        )
        for artist in library.artists
    ]

    album_coverage = [
        EntityCoverage(
            entity_id=album.browse_id,
            name=album.name,
            library_tracks=len(tracks_by_album.get(album.browse_id, [])),
            covered_tracks=sum(
                1
                for track in tracks_by_album.get(album.browse_id, [])
                if track.video_id in claimed_video_ids
            ),
        )
        for album in library.albums
    ]

    orphan_artists = tuple(
        sorted(
            (coverage for coverage in artist_coverage if coverage.is_orphan),
            key=lambda c: (-c.library_tracks, c.name.lower()),
        )
    )
    orphan_albums = tuple(
        sorted(
            (coverage for coverage in album_coverage if coverage.is_orphan),
            key=lambda c: (-c.library_tracks, c.name.lower()),
        )
    )

    orphan_tracks = tuple(
        sorted(
            (
                TrackRef(
                    video_id=track.video_id,
                    title=track.title,
                    artist=track.artist_name,
                    album=track.album_name,
                )
                for track in library.tracks
                if track.video_id not in claimed_video_ids
            ),
            key=lambda t: (t.artist or "~", t.album or "~", t.title),
        )
    )

    covered_tracks = sum(1 for track in library.tracks if track.video_id in claimed_video_ids)
    covered_artists = sum(1 for coverage in artist_coverage if coverage.covered_tracks > 0)
    covered_albums = sum(1 for coverage in album_coverage if coverage.covered_tracks > 0)

    stale_rules = tuple(w for w in sync_plan.warnings if w.code == WARNING_STALE_ID)

    return AuditReport(
        snapshot_id=library.id,
        total_artists=len(library.artists),
        total_albums=len(library.albums),
        total_tracks=len(library.tracks),
        covered_artists=covered_artists,
        covered_albums=covered_albums,
        covered_tracks=covered_tracks,
        orphan_artists=orphan_artists,
        orphan_albums=orphan_albums,
        orphan_tracks=orphan_tracks,
        stale_rules=stale_rules,
    )
