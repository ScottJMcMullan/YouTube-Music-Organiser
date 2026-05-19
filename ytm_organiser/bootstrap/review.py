"""Proposal-management helpers for ``ytm-organiser init``.

Bootstrap output is written to a per-timestamp file in the proposals
directory so the user can iterate (``--refine``) and explicitly accept
(``--accept TIMESTAMP``) before anything lands as ``rules.yaml`` in the
project root.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ytm_organiser.errors import BootstrapError
from ytm_organiser.paths import proposals_dir

__all__ = ["ProposalSummary", "accept_proposal", "list_proposals"]

_TIMESTAMP_RE = re.compile(r"^\d{8}T\d{6}Z$")


@dataclass(frozen=True)
class ProposalSummary:
    """Lightweight projection of a cached proposal for the ``init list`` view."""

    timestamp: str
    path: Path
    summary: str


def list_proposals() -> list[ProposalSummary]:
    """Return every cached proposal, oldest-first."""
    out: list[ProposalSummary] = []
    for path in sorted(proposals_dir().glob("*.yaml")):
        timestamp = path.stem
        if not _TIMESTAMP_RE.match(timestamp):
            continue
        out.append(
            ProposalSummary(
                timestamp=timestamp,
                path=path,
                summary=_summarise(path),
            )
        )
    return out


def accept_proposal(*, timestamp: str, destination: Path) -> Path:
    """Copy the proposal at ``timestamp`` to ``destination``.

    Args:
        timestamp: Timestamp of the proposal to adopt. Must match a file
            ``<timestamp>.yaml`` in the proposals directory.
        destination: Target path; usually ``./rules.yaml`` in the project.

    Returns:
        The destination path (unchanged from the argument).

    Raises:
        BootstrapError: If the proposal does not exist or the destination
            cannot be written.
    """
    if not _TIMESTAMP_RE.match(timestamp):
        msg = f"{timestamp!r} is not a valid proposal timestamp (expected YYYYMMDDTHHMMSSZ)."
        raise BootstrapError(msg)

    source = proposals_dir() / f"{timestamp}.yaml"
    if not source.exists():
        available = ", ".join(p.timestamp for p in list_proposals()) or "(none)"
        msg = f"proposal {timestamp} not found. Available proposals: {available}"
        raise BootstrapError(msg)

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(source.read_bytes())
    return destination


def _summarise(path: Path) -> str:
    """Return a one-line summary of a proposal for the ``init list`` output.

    Reads up to the first ``playlists:`` key and counts top-level keys
    inside it. Best-effort; failures produce a placeholder.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "(unreadable)"

    playlist_keys: list[str] = []
    in_playlists = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("playlists:"):
            in_playlists = True
            continue
        if in_playlists:
            if line and not line[0].isspace():
                break
            if line.startswith("  ") and not line.startswith("    ") and stripped.endswith(":"):
                playlist_keys.append(stripped.rstrip(":"))
    if not playlist_keys:
        return "(no playlists detected)"
    return f"{len(playlist_keys)} playlist(s): {', '.join(playlist_keys[:5])}"
