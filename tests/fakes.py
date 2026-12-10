"""In-memory stand-ins for :class:`~ytm_organiser.ytm_client.YTMClient`.

:class:`FakeYTMClient` records every write so tests can assert on call
shape and order, and serves library and playlist reads from plain fields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from ytm_organiser.models import RemotePlaylist
from ytm_organiser.ytm_client import BatchResult, YTMClient

if TYPE_CHECKING:
    from collections.abc import Iterable

    from ytm_organiser.models import Album, Artist, Track


@dataclass
class Call:
    """One recorded client method call."""

    method: str
    kwargs: dict[str, Any] = field(default_factory=dict)


@dataclass
class FakeYTMClient:
    """Minimal in-memory stand-in for the real client."""

    next_playlist_id: str = "PL_NEW"
    add_failure_for: set[str] = field(default_factory=set)
    remove_failure_for: set[str] = field(default_factory=set)
    calls: list[Call] = field(default_factory=list)
    created_playlists: dict[str, dict[str, Any]] = field(default_factory=dict)
    account_hash: str = "fake-account"
    artists: list[Artist] = field(default_factory=list)
    albums: list[Album] = field(default_factory=list)
    tracks: list[Track] = field(default_factory=list)
    playlists: dict[str, RemotePlaylist] = field(default_factory=dict)

    def fetch_library_artists(self) -> list[Artist]:
        return list(self.artists)

    def fetch_library_albums(self) -> list[Album]:
        return list(self.albums)

    def fetch_library_songs(self) -> list[Track]:
        return list(self.tracks)

    def fetch_library_playlists(self) -> list[tuple[str, str]]:
        return [(p.playlist_id, p.title) for p in self.playlists.values()]

    def fetch_playlist(self, playlist_id: str) -> RemotePlaylist:
        return self.playlists[playlist_id]

    def create_playlist(
        self,
        *,
        title: str,
        description: str,
        privacy: str,
        video_ids: Iterable[str] | None = None,
    ) -> str:
        self.calls.append(
            Call(
                "create_playlist",
                {
                    "title": title,
                    "description": description,
                    "privacy": privacy,
                    "video_ids": list(video_ids) if video_ids else None,
                },
            )
        )
        new_id = f"{self.next_playlist_id}_{len(self.created_playlists)}"
        self.created_playlists[new_id] = {"title": title, "tracks": list(video_ids or [])}
        return new_id

    def add_playlist_items(self, playlist_id: str, video_ids: Iterable[str]) -> BatchResult:
        ids = tuple(video_ids)
        self.calls.append(
            Call("add_playlist_items", {"playlist_id": playlist_id, "video_ids": list(ids)})
        )
        succeeded = tuple(v for v in ids if v not in self.add_failure_for)
        failed = {v: "fake failure" for v in ids if v in self.add_failure_for}
        return BatchResult(succeeded_video_ids=succeeded, failed=failed)

    def remove_playlist_items(
        self,
        playlist_id: str,
        entries: Iterable[tuple[str, str]],
    ) -> BatchResult:
        pairs = tuple(entries)
        self.calls.append(
            Call(
                "remove_playlist_items",
                {"playlist_id": playlist_id, "entries": [list(p) for p in pairs]},
            )
        )
        succeeded = tuple(v for v, _ in pairs if v not in self.remove_failure_for)
        failed = {v: "fake failure" for v, _ in pairs if v in self.remove_failure_for}
        return BatchResult(succeeded_video_ids=succeeded, failed=failed)


def as_client(fake: FakeYTMClient) -> YTMClient:
    """Type the fake as a :class:`YTMClient` for code that expects one."""
    return cast(YTMClient, fake)
