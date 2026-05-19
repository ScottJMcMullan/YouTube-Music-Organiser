"""Apply a :class:`~ytm_organiser.planner.SyncPlan` to YouTube Music.

The executor is the *only* component allowed to mutate remote state. It
processes the plan playlist-by-playlist in batches small enough to keep
ytmusicapi happy (see :data:`BATCH_SIZE`), checkpointing progress to the
in-flight directory before each call. On crash, the next ``sync`` run reads
the checkpoint and resumes from where the previous attempt left off.

Idempotency comes free from the way YouTube Music's API matches tracks by
``videoId``: re-adding a track that's already there is a no-op (we pass
``duplicates=False``), and re-issuing a remove for a track that's no longer
present is benign.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from ytm_organiser.errors import YTMClientError
from ytm_organiser.paths import inflight_dir
from ytm_organiser.planner import PlaylistPlan, SyncPlan

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ytm_organiser.rules.schema import Privacy, RulesFile
    from ytm_organiser.ytm_client import YTMClient

__all__ = [
    "BATCH_SIZE",
    "ExecutionResult",
    "PlaylistExecutionResult",
    "apply_plan",
    "list_inflight_checkpoints",
]

BATCH_SIZE = 100
"""Tracks per ``add``/``remove`` call. ytmusicapi tolerates more but this is
a safe value that keeps individual call sizes small enough to retry quickly."""

CHECKPOINT_SUFFIX = ".json"

logger = logging.getLogger(__name__)


@dataclass
class PlaylistExecutionResult:
    """Outcome for a single playlist within an execution run."""

    key: str
    playlist_id: str | None = None
    added_video_ids: list[str] = field(default_factory=list)
    removed_video_ids: list[str] = field(default_factory=list)
    add_failures: dict[str, str] = field(default_factory=dict)
    remove_failures: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    @property
    def succeeded(self) -> bool:
        """Return ``True`` if every requested change for this playlist landed."""
        return self.error is None and not self.add_failures and not self.remove_failures


@dataclass
class ExecutionResult:
    """Summary of an :func:`apply_plan` run."""

    run_id: str
    plan_id: str
    playlists: list[PlaylistExecutionResult] = field(default_factory=list)

    @property
    def succeeded(self) -> bool:
        """Return ``True`` iff every playlist's changes landed without error."""
        return all(p.succeeded for p in self.playlists)


def apply_plan(
    plan: SyncPlan,
    *,
    rules: RulesFile,
    client: YTMClient,
    run_id: str | None = None,
    resume: bool = True,
) -> ExecutionResult:
    """Execute ``plan`` against YouTube Music via ``client``.

    Args:
        plan: The plan to apply, as produced by :func:`ytm_organiser.planner.plan`.
        rules: The rules file the plan was generated from. Used for title /
            description / privacy on newly created playlists.
        client: A connected :class:`~ytm_organiser.ytm_client.YTMClient`.
        run_id: Identifier for this run; auto-generated if not supplied.
            Re-using a previous run's ID with ``resume=True`` resumes that
            run.
        resume: When ``True``, look for a matching checkpoint and skip
            actions it records as completed. Set ``False`` to force a fresh
            execution and overwrite the checkpoint.

    Returns:
        The :class:`ExecutionResult`. Inspect :attr:`ExecutionResult.succeeded`
        before declaring success; partial failures are captured per-playlist
        rather than raised.
    """
    plan_id = f"{plan.library_snapshot_id}:{plan.rules_file_hash}"
    rid = run_id or _new_run_id()
    checkpoint_path = inflight_dir() / f"{rid}{CHECKPOINT_SUFFIX}"
    state = _load_checkpoint(checkpoint_path) if resume else None
    if state is not None and state.get("plan_id") != plan_id:
        logger.warning(
            "checkpoint %s belongs to a different plan; starting fresh",
            checkpoint_path,
        )
        state = None

    result = ExecutionResult(run_id=rid, plan_id=plan_id)
    full_state: dict[str, Any] = state or {"plan_id": plan_id, "playlists": {}}

    for playlist_plan in plan.playlists:
        if playlist_plan.action == "noop":
            continue
        per_state = full_state["playlists"].setdefault(playlist_plan.key, {})
        per_result = _execute_playlist(
            plan=playlist_plan,
            rules=rules,
            client=client,
            per_state=per_state,
            checkpoint_path=checkpoint_path,
            full_state=full_state,
        )
        result.playlists.append(per_result)

    if result.succeeded:
        checkpoint_path.unlink(missing_ok=True)

    return result


# ---------------------------------------------------------------------------
# Per-playlist execution
# ---------------------------------------------------------------------------


def _execute_playlist(
    *,
    plan: PlaylistPlan,
    rules: RulesFile,
    client: YTMClient,
    per_state: dict[str, Any],
    checkpoint_path: Path,
    full_state: dict[str, Any],
) -> PlaylistExecutionResult:
    """Apply one playlist's portion of the plan, threading state through."""
    result = PlaylistExecutionResult(key=plan.key)

    try:
        playlist_id = _ensure_playlist(
            plan=plan,
            rules=rules,
            client=client,
            per_state=per_state,
            checkpoint_path=checkpoint_path,
            full_state=full_state,
        )
    except YTMClientError as exc:
        result.error = f"failed to ensure playlist exists: {exc}"
        return result

    result.playlist_id = playlist_id
    if not playlist_id:
        result.error = "playlist creation returned no ID"
        return result

    already_added: set[str] = set(per_state.get("added") or [])
    addition_ids = [
        a.track.video_id for a in plan.additions if a.track.video_id not in already_added
    ]
    for add_batch in _chunked(addition_ids, BATCH_SIZE):
        add_outcome = client.add_playlist_items(playlist_id, add_batch)
        result.added_video_ids.extend(add_outcome.succeeded_video_ids)
        result.add_failures.update(add_outcome.failed)
        already_added.update(add_outcome.succeeded_video_ids)
        per_state["added"] = sorted(already_added)
        _write_checkpoint(checkpoint_path, full_state)

    already_removed: set[str] = set(per_state.get("removed") or [])
    removal_pairs = [
        (r.track.video_id, r.set_video_id)
        for r in plan.removals
        if r.track.video_id not in already_removed
    ]
    for rm_batch in _chunked(removal_pairs, BATCH_SIZE):
        rm_outcome = client.remove_playlist_items(playlist_id, rm_batch)
        result.removed_video_ids.extend(rm_outcome.succeeded_video_ids)
        result.remove_failures.update(rm_outcome.failed)
        already_removed.update(rm_outcome.succeeded_video_ids)
        per_state["removed"] = sorted(already_removed)
        _write_checkpoint(checkpoint_path, full_state)

    return result


def _ensure_playlist(
    *,
    plan: PlaylistPlan,
    rules: RulesFile,
    client: YTMClient,
    per_state: dict[str, Any],
    checkpoint_path: Path,
    full_state: dict[str, Any],
) -> str:
    """Return the playlist's remote ID, creating it if necessary."""
    cached = per_state.get("playlist_id")
    if isinstance(cached, str) and cached:
        return cached

    if plan.action != "create":
        assert plan.existing_playlist_id is not None
        per_state["playlist_id"] = plan.existing_playlist_id
        _write_checkpoint(checkpoint_path, full_state)
        return plan.existing_playlist_id

    privacy: Privacy = rules.effective_privacy(plan.key)
    description = rules.playlists[plan.key].description
    new_id = client.create_playlist(
        title=plan.title,
        description=description,
        privacy=privacy.value,
    )
    per_state["playlist_id"] = new_id
    _write_checkpoint(checkpoint_path, full_state)
    return new_id


# ---------------------------------------------------------------------------
# Checkpoint I/O
# ---------------------------------------------------------------------------


def _new_run_id() -> str:
    """Return a short, sortable run identifier."""
    return uuid.uuid4().hex[:12]


def _load_checkpoint(path: Path) -> dict[str, object] | None:
    """Return the parsed checkpoint at ``path``, or ``None`` if absent or corrupt."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("ignoring corrupt checkpoint at %s", path)
        return None
    return data if isinstance(data, dict) else None


def _write_checkpoint(path: Path, state: dict[str, object]) -> None:
    """Persist the checkpoint atomically.

    Writes to a temp file in the same directory and renames over the target,
    so a crash mid-write can't leave a half-written checkpoint.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def list_inflight_checkpoints() -> list[Path]:
    """Return all in-flight checkpoint files currently on disk."""
    return sorted(inflight_dir().glob(f"*{CHECKPOINT_SUFFIX}"))


_T = TypeVar("_T")


def _chunked(items: Iterable[_T], size: int) -> Iterable[list[_T]]:
    """Yield successive slices of ``items`` no longer than ``size``.

    Locally redefined rather than pulled from itertools to keep typing
    explicit for the executor's mixed list element types.
    """
    batch: list[_T] = []
    for item in items:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch
