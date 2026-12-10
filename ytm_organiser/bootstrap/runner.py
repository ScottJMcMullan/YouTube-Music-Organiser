"""Anthropic-driven bootstrap of an initial ``rules.yaml``.

Hands a JSON-serialised :class:`~ytm_organiser.models.LibrarySnapshot` to
Claude alongside the static system prompt from
:mod:`ytm_organiser.bootstrap.prompt`, validates Claude's response against
the rules schema, and writes the result to the proposals directory.

Prompt caching keeps repeat invocations cheap. The system prompt and the
library JSON are both marked as cache breakpoints; only the user's
``--refine`` instruction changes between calls.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from ytm_organiser.bootstrap.prompt import (
    LIBRARY_SECTION_HEADER,
    SYSTEM_PROMPT,
    refine_instruction_section,
    user_instruction_section,
)
from ytm_organiser.errors import BootstrapError, ConfigError
from ytm_organiser.library import load_latest_snapshot
from ytm_organiser.paths import proposals_dir
from ytm_organiser.rules.loader import parse_rules_yaml

if TYPE_CHECKING:
    from anthropic.types.beta import BetaMessage

    from ytm_organiser.models import LibrarySnapshot
    from ytm_organiser.rules.schema import RulesFile

__all__ = ["BootstrapResult", "build_messages", "run_bootstrap", "serialise_library"]

DEFAULT_MODEL = "claude-opus-5-5"
"""Model used for bootstrap. Override with ``YTM_ORGANISER_BOOTSTRAP_MODEL``."""

# Thinking is always on for the default model and counts toward this limit.
DEFAULT_MAX_TOKENS = 64000

DEFAULT_EFFORT: Final = "medium"

_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_API_KEY_ENV = "ANTHROPIC_API_KEY"
_MODEL_ENV = "YTM_ORGANISER_BOOTSTRAP_MODEL"
_MAX_VALIDATION_RETRIES = 2

_YAML_BLOCK_RE = re.compile(r"```(?:yaml)?\s*\n(.*?)\n```", re.DOTALL)


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome of a successful :func:`run_bootstrap` call."""

    timestamp: str
    proposal_path: Path
    rules: RulesFile
    explanation: str
    input_tokens: int | None
    output_tokens: int | None


def run_bootstrap(
    *,
    refine: str | None = None,
    skip_confirmation: bool = False,
    snapshot: LibrarySnapshot | None = None,
    model: str | None = None,
) -> BootstrapResult:
    """Generate a rules.yaml proposal via Claude.

    Args:
        refine: Optional refinement instruction. When supplied, the most
            recent proposal is read and the prompt continues from it.
        skip_confirmation: When ``True``, do not prompt the user before
            sending a potentially expensive request. Defaults to ``False``
            for safety.
        snapshot: Override the snapshot used (handy for tests). Defaults to
            :func:`ytm_organiser.library.load_latest_snapshot`.
        model: Override the Claude model ID. Defaults to the value in
            :data:`DEFAULT_MODEL` or ``$YTM_ORGANISER_BOOTSTRAP_MODEL``.

    Returns:
        The :class:`BootstrapResult` summarising the proposal that was
        written.

    Raises:
        BootstrapError: If the Anthropic API call fails, the response is
            not valid YAML matching the schema after the retry budget is
            exhausted, or the cache is empty.
    """
    api_key = os.environ.get(_API_KEY_ENV, "").strip()
    if not api_key:
        msg = (
            f"${_API_KEY_ENV} is not set. Get a key from "
            "https://console.anthropic.com/ and export it before running "
            "`ytm-organiser init`."
        )
        raise BootstrapError(msg)

    snap = snapshot or load_latest_snapshot()
    if snap is None:
        msg = "no library snapshot is cached. Run `ytm-organiser library refresh` before `init`."
        raise BootstrapError(msg)

    previous_yaml: str | None = None
    if refine is not None:
        previous_yaml = _load_latest_proposal_text()
        if previous_yaml is None:
            msg = "no prior proposal to refine. Run `ytm-organiser init` (without --refine) first."
            raise BootstrapError(msg)

    messages = build_messages(
        snapshot=snap,
        instruction=refine if refine is None else None,
        refine=refine,
        previous_yaml=previous_yaml,
    )

    if not skip_confirmation:
        # Cheap heuristic — exact token count requires the API. Sum lengths
        # divided by 4 is a decent under-estimate. The UI layer can call
        # this function with skip_confirmation=True after its own prompt.
        approx_chars = 0
        for message in messages:
            blocks = cast(list[dict[str, Any]], message["content"])
            for block in blocks:
                approx_chars += len(_text_of(block))
        print(
            f"About to send ~{approx_chars // 4} tokens to Claude. "
            "Re-run with --yes to skip this notice."
        )

    response_text, usage = _call_claude(api_key, messages, model)

    yaml_text = _extract_yaml(response_text)
    rules = _validate_yaml_with_retry(api_key, messages, response_text, yaml_text, model)

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    proposal_path = proposals_dir() / f"{timestamp}.yaml"
    proposal_path.write_text(yaml_text, encoding="utf-8")

    explanation = _extract_prose(response_text)
    return BootstrapResult(
        timestamp=timestamp,
        proposal_path=proposal_path,
        rules=rules,
        explanation=explanation,
        input_tokens=usage.get("input_tokens"),
        output_tokens=usage.get("output_tokens"),
    )


def build_messages(
    *,
    snapshot: LibrarySnapshot,
    instruction: str | None,
    refine: str | None = None,
    previous_yaml: str | None = None,
) -> list[dict[str, object]]:
    """Construct the Anthropic ``messages`` payload, with cache breakpoints.

    The library JSON is its own user-turn content block flagged with
    ``cache_control``: ``ephemeral`` so it can be reused across refines
    without re-sending. The user's instruction (or refinement) is appended
    as a separate, *non-cached* content block.
    """
    library_json = serialise_library(snapshot)
    user_blocks: list[dict[str, object]] = [
        {"type": "text", "text": LIBRARY_SECTION_HEADER},
        {
            "type": "text",
            "text": f"```json\n{library_json}\n```",
            "cache_control": {"type": "ephemeral"},
        },
    ]
    if refine is not None and previous_yaml is not None:
        instruction_text = refine_instruction_section(previous_yaml, refine)
    else:
        instruction_text = user_instruction_section(instruction)
    user_blocks.append({"type": "text", "text": instruction_text})

    return [{"role": "user", "content": user_blocks}]


def _call_claude(
    api_key: str,
    messages: list[dict[str, object]],
    model: str | None,
) -> tuple[str, dict[str, int]]:
    """Hit the Anthropic Messages API and return ``(text, usage_dict)``."""
    # Lazy import keeps the rest of the package importable without the SDK.
    from anthropic import Anthropic  # noqa: PLC0415

    client = Anthropic(api_key=api_key)
    resolved_model = model or os.environ.get(_MODEL_ENV, "").strip() or DEFAULT_MODEL
    system_blocks = [
        {
            "type": "text",
            "text": SYSTEM_PROMPT,
            "cache_control": {"type": "ephemeral"},
        }
    ]
    try:
        with client.beta.messages.stream(
            model=resolved_model,
            max_tokens=DEFAULT_MAX_TOKENS,
            output_config={"effort": DEFAULT_EFFORT},
            betas=[_FALLBACK_BETA],
            fallbacks="default",
            system=cast(Any, system_blocks),
            messages=cast(Any, messages),
        ) as stream:
            response = stream.get_final_message()
    except Exception as exc:  # pragma: no cover - network-dependent
        msg = f"Anthropic API call failed: {type(exc).__name__}: {exc}"
        raise BootstrapError(msg) from exc

    return _read_response(response)


def _read_response(response: BetaMessage) -> tuple[str, dict[str, int]]:
    """Return ``(text, usage_dict)``, raising if Claude refused or ran out of tokens."""
    if response.stop_reason == "refusal":
        category = response.stop_details.category if response.stop_details else None
        msg = f"Claude declined the request (refusal category: {category or 'unspecified'})."
        raise BootstrapError(msg)
    if response.stop_reason == "max_tokens":
        msg = f"Claude's response hit the {DEFAULT_MAX_TOKENS}-token limit before it finished."
        raise BootstrapError(msg)

    text = "".join(block.text for block in response.content if block.type == "text")
    usage = {
        "input_tokens": getattr(response.usage, "input_tokens", None),
        "output_tokens": getattr(response.usage, "output_tokens", None),
    }
    return text, {k: v for k, v in usage.items() if v is not None}


def _extract_yaml(text: str) -> str:
    """Return the first fenced YAML block from ``text``.

    Raises :class:`BootstrapError` if no fenced block is found, since that's
    a clear sign Claude ignored its instructions.
    """
    match = _YAML_BLOCK_RE.search(text)
    if match is None:
        msg = (
            "Claude's response did not contain a fenced YAML block. "
            "Re-run; if the problem persists, the bootstrap prompt may need updating."
        )
        raise BootstrapError(msg)
    return match.group(1).strip()


def _extract_prose(text: str) -> str:
    """Strip fenced blocks from ``text`` and return what's left — the explanation."""
    return _YAML_BLOCK_RE.sub("", text).strip()


def _validate_yaml_with_retry(
    api_key: str,
    messages: list[dict[str, object]],
    response_text: str,
    yaml_text: str,
    model: str | None,
) -> RulesFile:
    """Validate the YAML and retry on failure up to :data:`_MAX_VALIDATION_RETRIES`.

    On a validation failure, the validator's error message is fed back to
    Claude in a follow-up turn so it can self-correct.
    """
    for attempt in range(_MAX_VALIDATION_RETRIES + 1):
        try:
            return parse_rules_yaml(yaml_text, source=f"<claude attempt {attempt + 1}>")
        except ConfigError as exc:
            if attempt == _MAX_VALIDATION_RETRIES:
                msg = (
                    "Claude's response failed schema validation after "
                    f"{_MAX_VALIDATION_RETRIES + 1} attempts:\n{exc}"
                )
                raise BootstrapError(msg) from exc

            messages = [
                *messages,
                {"role": "assistant", "content": [{"type": "text", "text": response_text}]},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "That YAML failed validation:\n\n"
                                f"{exc}\n\n"
                                "Return a corrected `rules.yaml` in the same format."
                            ),
                        }
                    ],
                },
            ]
            response_text, _ = _call_claude(api_key, messages, model)
            yaml_text = _extract_yaml(response_text)
    # The for-loop returns or raises on every path; an exit here is impossible.
    raise BootstrapError("unreachable")


def serialise_library(snapshot: LibrarySnapshot) -> str:
    """Return a compact JSON dump suitable for the bootstrap prompt.

    Drops the snapshot ID and timestamp (irrelevant to Claude) and uses
    short keys to keep the token count down. Each entity row is also
    enriched with metadata the LLM would otherwise have to derive by
    scanning the whole snapshot:

    * ``track_count`` on artists and albums lets Claude rank by
      importance at a glance.
    * ``same_name_as`` on artists flags YouTube Music's "one act,
      multiple browse IDs" cases so Claude includes all sibling IDs
      in any rule that targets the artist.
    * ``possible_variant_of`` on artists flags collaboration entries
      (e.g. ``"Clutch, Jean-Paul Gaster, ..."``) with the parent
      artist IDs they're likely a variant of, so Claude knows to
      either reuse the parent's rule, prefer an album rule, or add
      the variant ID to the relevant playlist.

    Same shape regardless of whether the library JSON is being sent
    via the Anthropic SDK by :func:`run_bootstrap` or printed by
    ``ytm-organiser library export`` for a bring-your-own-LLM
    workflow.
    """
    artist_track_counts = _count_tracks_by_artist(snapshot)
    album_track_counts = _count_tracks_by_album(snapshot)
    same_name = _detect_same_name_artists(snapshot)
    variants = _detect_collab_variants(snapshot)

    artist_rows: list[dict[str, object]] = []
    for a in snapshot.artists:
        row: dict[str, object] = {
            "id": a.browse_id,
            "name": a.name,
            "track_count": artist_track_counts.get(a.browse_id, 0),
        }
        if a.browse_id in same_name:
            row["same_name_as"] = same_name[a.browse_id]
        if a.browse_id in variants:
            row["possible_variant_of"] = variants[a.browse_id]
        artist_rows.append(row)

    payload = {
        "artists": artist_rows,
        "albums": [
            {
                "id": al.browse_id,
                "name": al.name,
                "artist_id": al.artist_browse_id,
                "artist_name": al.artist_name,
                "track_count": album_track_counts.get(al.browse_id, 0),
            }
            for al in snapshot.albums
        ],
        "tracks": [
            {
                "id": t.video_id,
                "title": t.title,
                "artist_id": t.artist_browse_id,
                "artist": t.artist_name,
                "album_id": t.album_browse_id,
                "album": t.album_name,
            }
            for t in snapshot.tracks
        ],
    }
    return json.dumps(payload, separators=(",", ":"), default=str)


def _count_tracks_by_artist(snapshot: LibrarySnapshot) -> dict[str, int]:
    """Return ``{artist_browse_id: track_count}`` across the snapshot."""
    counts: dict[str, int] = defaultdict(int)
    for track in snapshot.tracks:
        if track.artist_browse_id is not None:
            counts[track.artist_browse_id] += 1
    return dict(counts)


def _count_tracks_by_album(snapshot: LibrarySnapshot) -> dict[str, int]:
    """Return ``{album_browse_id: track_count}`` across the snapshot."""
    counts: dict[str, int] = defaultdict(int)
    for track in snapshot.tracks:
        if track.album_browse_id is not None:
            counts[track.album_browse_id] += 1
    return dict(counts)


def _detect_same_name_artists(snapshot: LibrarySnapshot) -> dict[str, list[str]]:
    """Return ``{artist_id: [sibling_ids]}`` for artists sharing a display name.

    YouTube Music occasionally assigns the same act two browse IDs
    (e.g. one channel ID and a separate "topic" auto-generated
    channel). Both can appear in the library snapshot under identical
    names. Surfacing the sibling IDs lets the LLM put every variant
    into rules that target the artist.
    """
    by_name: dict[str, list[str]] = defaultdict(list)
    for artist in snapshot.artists:
        by_name[artist.name].append(artist.browse_id)
    return {
        browse_id: [sibling for sibling in ids if sibling != browse_id]
        for _name, ids in by_name.items()
        if len(ids) >= _MIN_DUPLICATES
        for browse_id in ids
    }


# Common collab separators: ", ", " & ", " feat ", " ft ", " and " (case-insensitive).
_COLLAB_SEPARATOR = re.compile(r"\s*(?:,|&|\bfeat\b\.?|\bft\b\.?|\band\b)\s*", re.IGNORECASE)

# A name collision needs at least this many IDs to be worth surfacing;
# a collab needs at least this many segments to be considered a collab.
_MIN_DUPLICATES = 2
_MIN_COLLAB_SEGMENTS = 2


def _collab_segments(name: str) -> list[str]:
    """Split a collab-style artist name into its component segments.

    Returns a list of cleaned segments. A name with no collab
    separators returns a single-element list — callers detect "is a
    collab" via ``len(segments) >= 2``.
    """
    return [seg.strip() for seg in _COLLAB_SEPARATOR.split(name) if seg.strip()]


def _detect_collab_variants(snapshot: LibrarySnapshot) -> dict[str, list[str]]:
    """Return ``{collab_artist_id: [parent_artist_ids]}`` for likely collab entries.

    An artist is a "collab variant" when its display name splits on
    common collaboration separators into ≥2 segments, and one of
    those segments exactly matches another artist's name. The
    other artist's browse IDs become the candidate parents. Strict
    exact-match by design — we don't want to fabricate relationships
    via fuzzy matching, since the LLM would then propagate the noise
    into rules.
    """
    name_to_ids: dict[str, list[str]] = defaultdict(list)
    for artist in snapshot.artists:
        name_to_ids[artist.name].append(artist.browse_id)

    variants: dict[str, list[str]] = {}
    for artist in snapshot.artists:
        segments = _collab_segments(artist.name)
        if len(segments) < _MIN_COLLAB_SEGMENTS:
            continue
        parents: list[str] = []
        for segment in segments:
            for parent_id in name_to_ids.get(segment, ()):
                if parent_id != artist.browse_id and parent_id not in parents:
                    parents.append(parent_id)
        if parents:
            variants[artist.browse_id] = parents
    return variants


def _load_latest_proposal_text() -> str | None:
    """Return the contents of the most recent proposal, or ``None`` if absent."""
    files = sorted(proposals_dir().glob("*.yaml"))
    if not files:
        return None
    return files[-1].read_text(encoding="utf-8")


def _text_of(block: object) -> str:
    """Return the text from a message content block, robust to shape."""
    if isinstance(block, dict):
        value = block.get("text")
        if isinstance(value, str):
            return value
    return ""
