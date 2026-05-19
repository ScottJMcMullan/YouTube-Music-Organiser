"""Pure planning logic.

Given a :class:`~ytm_organiser.rules.schema.RulesFile`, a
:class:`~ytm_organiser.models.LibrarySnapshot`, and the current
:class:`~ytm_organiser.models.RemotePlaylistState`, :func:`plan` returns a
:class:`SyncPlan` describing exactly what should change. The function is
pure: no I/O, no clock reads, no randomness, no globals. The caller passes
``now`` and ``rules_hash`` explicitly.

Pure-ness is the whole point. Everything that *could* be wrong about the
tool's behaviour lives here, so unit tests cover the surface exhaustively
without touching the network or filesystem.

Precedence rules
----------------
Within a single playlist:

* A track-level **exclude** always wins. The track is never added.
* An album-level **exclude** wins over album-level and artist-level
  includes, but loses to a track-level include.
* An artist-level **exclude** wins over an artist-level include only.
  Album-level and track-level includes still pull the track in.

A track may match several include rules in a playlist; every matching rule
is recorded in :attr:`TrackAddition.reasons` so dry-run output can show the
user why each addition is there.

A track in a managed playlist that no include rule matches (or that any
applicable exclude blocks) is removed. Removals classify their reason
(``not_in_rules``, ``excluded``, ``no_longer_in_library``).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ytm_organiser.errors import PlanError
from ytm_organiser.models import LibrarySnapshot, RemotePlaylist, RemotePlaylistState, Track
from ytm_organiser.rules.schema import PlaylistKey, PlaylistRule, RuleEntry, RulesFile

YTM_PLAYLIST_TRACK_LIMIT = 5000
"""YouTube Music's hard limit on tracks per playlist."""

WARNING_STALE_ID = "stale_id"
WARNING_EMPTY_MATCH = "empty_match"
WARNING_GHOST_TRACK = "ghost_track"


RuleKind = Literal["artist", "album", "track"]
RemovalReason = Literal["not_in_rules", "excluded", "no_longer_in_library"]
PlaylistAction = Literal["create", "update", "noop"]


class TrackRef(BaseModel):
    """Lightweight display projection of a track for plan output.

    Distinct from :class:`ytm_organiser.models.Track` so a saved plan can be
    rendered without the full library snapshot still being available.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    video_id: str
    title: str
    artist: str | None = None
    album: str | None = None


class RuleTrace(BaseModel):
    """The reason a track was added to a playlist by the planner."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    playlist_key: str
    rule_kind: RuleKind
    rule_id: str
    rule_display: str


class TrackAddition(BaseModel):
    """A track that the planner wants to add to a playlist."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    track: TrackRef
    reasons: tuple[RuleTrace, ...] = Field(min_length=1)


class TrackRemoval(BaseModel):
    """A track currently in a managed playlist that the planner wants gone."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    track: TrackRef
    current_position: int = Field(ge=0)
    set_video_id: str
    reason: RemovalReason


class PlanWarning(BaseModel):
    """A non-fatal issue surfaced by the planner.

    ``--strict`` upgrades warnings to a :class:`~ytm_organiser.errors.PlanError`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    playlist_key: str | None = None


class PlaylistPlan(BaseModel):
    """Per-playlist actions extracted from the full sync plan."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str
    title: str
    action: PlaylistAction
    existing_playlist_id: str | None = None
    additions: tuple[TrackAddition, ...] = ()
    removals: tuple[TrackRemoval, ...] = ()
    final_track_count: int = Field(ge=0)


class SyncPlan(BaseModel):
    """The full sync plan produced by :func:`plan`.

    The plan is self-contained: it carries everything the executor needs and
    everything the renderer needs to show the user, including the snapshot
    ID and rules hash so changes between planning and applying can be
    detected.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    generated_at: datetime
    library_snapshot_id: str
    rules_file_hash: str
    playlists: tuple[PlaylistPlan, ...]
    warnings: tuple[PlanWarning, ...] = ()

    @property
    def has_changes(self) -> bool:
        """Return ``True`` if any playlist would change as a result of this plan."""
        return any(p.action != "noop" for p in self.playlists)

    @property
    def total_additions(self) -> int:
        """Return the total number of track additions across all playlists."""
        return sum(len(p.additions) for p in self.playlists)

    @property
    def total_removals(self) -> int:
        """Return the total number of track removals across all playlists."""
        return sum(len(p.removals) for p in self.playlists)


def plan(
    rules: RulesFile,
    library: LibrarySnapshot,
    remote: RemotePlaylistState,
    *,
    rules_hash: str,
    scope: tuple[str, ...] | None = None,
    strict: bool = False,
    now: datetime | None = None,
) -> SyncPlan:
    """Compute the sync plan.

    Args:
        rules: Validated rules file.
        library: Library snapshot from the most recent scan.
        remote: Current state of managed playlists on YouTube Music.
        rules_hash: Short hash of the rules file; recorded in the returned plan.
        scope: Optional restriction to a subset of playlist keys. ``None``
            plans for every playlist in ``rules``.
        strict: When ``True``, any warning becomes a
            :class:`~ytm_organiser.errors.PlanError`.
        now: Override for ``generated_at`` — pass through from tests. Defaults
            to ``datetime.now(UTC)``.

    Returns:
        The :class:`SyncPlan`.

    Raises:
        PlanError: If a playlist's final track count would exceed
            :data:`YTM_PLAYLIST_TRACK_LIMIT`, or ``strict`` was set and at
            least one warning was emitted, or ``scope`` references a
            playlist key not declared in ``rules``.
    """
    if scope is not None:
        unknown = sorted(set(scope) - set(rules.playlists))
        if unknown:
            joined = ", ".join(unknown)
            msg = f"--playlist references unknown playlist key(s): {joined}"
            raise PlanError(msg)

    generated_at = now or datetime.now(UTC)
    warnings: list[PlanWarning] = []
    playlist_plans: list[PlaylistPlan] = []

    library_track_ids = {t.video_id for t in library.tracks}
    library_album_ids = {a.browse_id for a in library.albums}
    library_artist_ids = {a.browse_id for a in library.artists}

    for key, rule in rules.playlists.items():
        if scope is not None and key not in scope:
            continue

        warnings.extend(
            _validate_rule_ids(
                playlist_key=key,
                rule=rule,
                library_track_ids=library_track_ids,
                library_album_ids=library_album_ids,
                library_artist_ids=library_artist_ids,
            )
        )

        desired = _compute_desired_tracks(
            playlist_key=key,
            rule_includes=rule.include,
            rule_excludes=rule.exclude,
            library=library,
        )

        if not desired and rule.include:
            warnings.append(
                PlanWarning(
                    code=WARNING_EMPTY_MATCH,
                    playlist_key=key,
                    message=(
                        f"playlist '{key}' has include rules but no tracks in the "
                        f"library matched. Was the cache scanned recently? "
                        f"Try `ytm-organiser library refresh`."
                    ),
                )
            )

        remote_playlist = remote.by_key.get(key)
        existing_ids_by_position: dict[str, int] = {}
        existing_set_video_ids: dict[str, str] = {}
        ghost_video_ids: set[str] = set()
        if remote_playlist is not None:
            for entry in remote_playlist.entries:
                existing_ids_by_position.setdefault(entry.video_id, entry.position)
                existing_set_video_ids.setdefault(entry.video_id, entry.set_video_id)
                if not entry.is_available:
                    ghost_video_ids.add(entry.video_id)

        existing_video_ids = set(existing_ids_by_position)
        desired_video_ids = set(desired)

        # Additions: in desired but not yet present remotely.
        addition_video_ids = desired_video_ids - existing_video_ids
        additions = tuple(
            sorted(
                (_addition_for(video_id, desired, library) for video_id in addition_video_ids),
                key=lambda a: (a.track.artist or "", a.track.album or "", a.track.title),
            )
        )

        # Removals: in remote, but not in desired. Classify each.
        removal_video_ids = existing_video_ids - desired_video_ids
        removals = tuple(
            sorted(
                (
                    _removal_for(
                        video_id=video_id,
                        position=existing_ids_by_position[video_id],
                        set_video_id=existing_set_video_ids[video_id],
                        library=library,
                        remote_title=_remote_title(remote_playlist, video_id),
                        excluded=_is_excluded_at_any_level(
                            video_id=video_id,
                            rule_excludes=rule.exclude,
                            library=library,
                        ),
                        ghost=video_id in ghost_video_ids,
                    )
                    for video_id in removal_video_ids
                ),
                key=lambda r: r.current_position,
            )
        )

        final_count = len(existing_video_ids - removal_video_ids) + len(addition_video_ids)
        if final_count > YTM_PLAYLIST_TRACK_LIMIT:
            msg = (
                f"playlist '{key}' would contain {final_count} tracks after sync, "
                f"exceeding YouTube Music's {YTM_PLAYLIST_TRACK_LIMIT}-track cap. "
                "Split the playlist into smaller ones in rules.yaml."
            )
            raise PlanError(msg)

        if remote_playlist is None:
            action: PlaylistAction = "create"
        elif additions or removals:
            action = "update"
        else:
            action = "noop"

        playlist_plans.append(
            PlaylistPlan(
                key=key,
                title=rules.effective_title(key),
                action=action,
                existing_playlist_id=(remote_playlist.playlist_id if remote_playlist else None),
                additions=additions,
                removals=removals,
                final_track_count=final_count,
            )
        )

    if strict and warnings:
        joined = "\n  ".join(w.message for w in warnings)
        msg = f"--strict: {len(warnings)} warning(s) treated as errors:\n  {joined}"
        raise PlanError(msg)

    return SyncPlan(
        generated_at=generated_at,
        library_snapshot_id=library.id,
        rules_file_hash=rules_hash,
        playlists=tuple(playlist_plans),
        warnings=tuple(warnings),
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _compute_desired_tracks(
    *,
    playlist_key: PlaylistKey,
    rule_includes: tuple[RuleEntry, ...],
    rule_excludes: tuple[RuleEntry, ...],
    library: LibrarySnapshot,
) -> dict[str, list[RuleTrace]]:
    """Return ``{video_id: [reasons]}`` for every track desired in this playlist.

    A track survives the exclusion pass according to the precedence rules
    documented at module level.
    """
    by_track_id = {t.video_id: t for t in library.tracks}

    excluded_track_ids: set[str] = set()
    excluded_album_ids: set[str] = set()
    excluded_artist_ids: set[str] = set()
    for entry in rule_excludes:
        if entry.kind == "track":
            assert entry.track is not None
            excluded_track_ids.add(entry.track.id)
        elif entry.kind == "album":
            assert entry.album is not None
            excluded_album_ids.add(entry.album.id)
        else:
            assert entry.artist is not None
            excluded_artist_ids.add(entry.artist.id)

    # Bucket matching include rules by track. We need *all* matching rules for
    # the reasons list, plus the precedence level so excludes apply correctly.
    matches: dict[str, list[tuple[RuleKind, RuleTrace]]] = defaultdict(list)

    for entry in rule_includes:
        if entry.kind == "track":
            assert entry.track is not None
            tref = entry.track
            track = by_track_id.get(tref.id)
            if track is None:
                continue
            matches[track.video_id].append(
                (
                    "track",
                    RuleTrace(
                        playlist_key=playlist_key,
                        rule_kind="track",
                        rule_id=tref.id,
                        rule_display=tref.name or track.title,
                    ),
                )
            )
        elif entry.kind == "album":
            assert entry.album is not None
            aref = entry.album
            for track in library.tracks_by_album(aref.id):
                matches[track.video_id].append(
                    (
                        "album",
                        RuleTrace(
                            playlist_key=playlist_key,
                            rule_kind="album",
                            rule_id=aref.id,
                            rule_display=aref.name or track.album_name or aref.id,
                        ),
                    )
                )
        else:
            assert entry.artist is not None
            arref = entry.artist
            for track in library.tracks_by_artist(arref.id):
                matches[track.video_id].append(
                    (
                        "artist",
                        RuleTrace(
                            playlist_key=playlist_key,
                            rule_kind="artist",
                            rule_id=arref.id,
                            rule_display=arref.name or track.artist_name or arref.id,
                        ),
                    )
                )

    desired: dict[str, list[RuleTrace]] = {}
    for video_id, matching_rules in matches.items():
        track = by_track_id[video_id]
        if not _track_passes_excludes(
            track=track,
            include_kinds={k for k, _ in matching_rules},
            excluded_track_ids=excluded_track_ids,
            excluded_album_ids=excluded_album_ids,
            excluded_artist_ids=excluded_artist_ids,
        ):
            continue
        desired[video_id] = [trace for _, trace in matching_rules]
    return desired


def _track_passes_excludes(
    *,
    track: Track,
    include_kinds: set[RuleKind],
    excluded_track_ids: set[str],
    excluded_album_ids: set[str],
    excluded_artist_ids: set[str],
) -> bool:
    """Return ``True`` if the track survives this playlist's exclusion pass.

    Precedence:
      * A track-level exclude always wins.
      * An album-level exclude loses to a track-level include.
      * An artist-level exclude loses to a track-level or album-level include.
    """
    if track.video_id in excluded_track_ids:
        return False

    if (
        track.album_browse_id is not None
        and track.album_browse_id in excluded_album_ids
        and "track" not in include_kinds
    ):
        return False

    if (  # noqa: SIM103 - read order matches precedence rule above
        track.artist_browse_id is not None
        and track.artist_browse_id in excluded_artist_ids
        and "track" not in include_kinds
        and "album" not in include_kinds
    ):
        return False

    return True


def _is_excluded_at_any_level(
    *,
    video_id: str,
    rule_excludes: tuple[RuleEntry, ...],
    library: LibrarySnapshot,
) -> bool:
    """Return ``True`` if any exclude rule references this track at any level.

    Used only to classify removal *reason* — the precedence-aware decision
    happens upstream in :func:`_compute_desired_tracks`.
    """
    track = library.track_by_id(video_id)
    for entry in rule_excludes:
        if entry.kind == "track" and entry.track and entry.track.id == video_id:
            return True
        if (
            track is not None
            and entry.kind == "album"
            and entry.album
            and entry.album.id == track.album_browse_id
        ):
            return True
        if (
            track is not None
            and entry.kind == "artist"
            and entry.artist
            and entry.artist.id == track.artist_browse_id
        ):
            return True
    return False


def _addition_for(
    video_id: str,
    desired: dict[str, list[RuleTrace]],
    library: LibrarySnapshot,
) -> TrackAddition:
    """Build a :class:`TrackAddition` for the given track ID."""
    track = library.track_by_id(video_id)
    assert track is not None, "addition computed from desired set must exist in library"
    return TrackAddition(
        track=TrackRef(
            video_id=track.video_id,
            title=track.title,
            artist=track.artist_name,
            album=track.album_name,
        ),
        reasons=tuple(desired[video_id]),
    )


def _remote_title(remote_playlist: RemotePlaylist | None, video_id: str) -> str:
    """Look up the title YTM has for ``video_id`` in ``remote_playlist``.

    Falls back to the video ID if no entry matches.
    """
    if remote_playlist is None:
        return video_id
    for entry in remote_playlist.entries:
        if entry.video_id == video_id:
            return entry.title
    return video_id


def _removal_for(
    *,
    video_id: str,
    position: int,
    set_video_id: str,
    library: LibrarySnapshot,
    remote_title: str,
    excluded: bool,
    ghost: bool,
) -> TrackRemoval:
    """Build a :class:`TrackRemoval` and classify its reason."""
    track = library.track_by_id(video_id)
    if track is not None:
        ref = TrackRef(
            video_id=track.video_id,
            title=track.title,
            artist=track.artist_name,
            album=track.album_name,
        )
    else:
        ref = TrackRef(video_id=video_id, title=remote_title)

    if ghost or track is None:
        reason: RemovalReason = "no_longer_in_library"
    elif excluded:
        reason = "excluded"
    else:
        reason = "not_in_rules"

    return TrackRemoval(
        track=ref,
        current_position=position,
        set_video_id=set_video_id,
        reason=reason,
    )


def _validate_rule_ids(
    *,
    playlist_key: PlaylistKey,
    rule: PlaylistRule,
    library_track_ids: set[str],
    library_album_ids: set[str],
    library_artist_ids: set[str],
) -> list[PlanWarning]:
    """Emit a warning for every rule entry referencing an ID not in the library."""
    warnings: list[PlanWarning] = []
    entries: list[tuple[str, RuleEntry]] = [
        *(("include", entry) for entry in rule.include),
        *(("exclude", entry) for entry in rule.exclude),
    ]

    for direction, entry in entries:
        kind = entry.kind
        ref_id = entry.ref_id
        in_library = (
            (kind == "track" and ref_id in library_track_ids)
            or (kind == "album" and ref_id in library_album_ids)
            or (kind == "artist" and ref_id in library_artist_ids)
        )
        if not in_library:
            warnings.append(
                PlanWarning(
                    code=WARNING_STALE_ID,
                    playlist_key=playlist_key,
                    message=(
                        f"playlist '{playlist_key}' {direction}s {kind} "
                        f"{ref_id!r} ({entry.display}) which is not in the "
                        "library snapshot. Refresh the cache or remove the rule."
                    ),
                )
            )
    return warnings
