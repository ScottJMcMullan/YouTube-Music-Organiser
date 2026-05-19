"""Thin typed wrapper around :mod:`ytmusicapi`.

This is the only module in the package that imports :mod:`ytmusicapi`
directly. Every call goes through the :class:`YTMClient` interface so
callers (the library scanner and the executor) can be unit-tested without
touching the network. Retry/backoff is centralised here with
:mod:`tenacity` and surfaces as :class:`~ytm_organiser.errors.YTMClientError`
or :class:`~ytm_organiser.errors.RateLimitedError` after the budget is
exhausted.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from tenacity import (
    RetryError,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ytm_organiser.auth import detect_active_credentials, load_token_payload
from ytm_organiser.errors import AuthError, RateLimitedError, YTMClientError
from ytm_organiser.models import (
    Album,
    Artist,
    RemotePlaylist,
    RemotePlaylistEntry,
    Track,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ytmusicapi import YTMusic

__all__ = ["LIBRARY_FETCH_LIMIT", "BatchResult", "YTMClient"]

LIBRARY_FETCH_LIMIT = 5000
"""Per-call cap on library fetches. ytmusicapi paginates internally, but the
limit parameter still controls how many items it asks for in total."""

_MAX_ATTEMPTS = 5
_BACKOFF_BASE_SECONDS = 1.5
_BACKOFF_CAP_SECONDS = 30.0

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BatchResult:
    """Outcome of a single executor batch (addition or removal).

    Attributes:
        succeeded_video_ids: Track IDs we believe were successfully processed.
        failed: ``{video_id: error_message}`` for any that failed; non-empty
            iff the batch was partially applied.
    """

    succeeded_video_ids: tuple[str, ...]
    failed: dict[str, str]


def _is_retryable(exc: BaseException) -> bool:
    """Return ``True`` if the exception should trigger a retry.

    ytmusicapi raises generic :class:`Exception` subclasses; we err on the
    side of retrying network-shaped errors and not retrying auth or shape
    errors. The :class:`RateLimitedError` we raise ourselves is always
    retryable.
    """
    if isinstance(exc, AuthError):
        return False
    name = type(exc).__name__.lower()
    return "rate" in name or "timeout" in name or "http" in name or "connection" in name


def _normalise_artist_id(raw: object) -> str | None:
    """Normalise a YouTube Music artist browse ID to the ``MPLAUC...`` form.

    ytmusicapi returns artist identifiers in two different shapes depending on
    the endpoint:

    * ``get_library_artists()`` → ``MPLAUC...`` (the "music profile" form,
      which is what ``ytmusicapi`` deliberately reshapes into and what the
      bootstrap LLM sees in our library export).
    * ``get_library_songs()`` track-level ``artists[].id`` → bare ``UC...``
      channel IDs.

    Without normalisation, the planner's ``tracks_by_artist(rule.id)`` lookup
    silently fails for every artist-level rule. Canonicalise to ``MPLAUC...``
    at scan time so artist IDs are directly comparable across artists,
    albums and tracks.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith("MPLA"):
        return text
    if text.startswith("UC"):
        return "MPLA" + text
    # Some artists (rare) use a different prefix entirely; pass through
    # unchanged so we don't fabricate an ID that doesn't exist.
    return text


def _account_hash_from_payload(payload: dict[str, object]) -> str:
    """Return a stable hash identifying the authenticated user.

    Hashes the most stable secret available in the credential payload:
    refresh token for OAuth, cookie for browser auth. Used as
    :attr:`LibrarySnapshot.account_hash` so snapshots invalidate when the
    user authenticates as a different account.
    """
    seed: object = (
        payload.get("refresh_token")
        or payload.get("access_token")
        or payload.get("cookie")
        or payload.get("Cookie")
        or ""
    )
    if not isinstance(seed, str):
        seed = str(seed)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


class YTMClient:
    """Typed, retry-aware façade over :class:`ytmusicapi.YTMusic`.

    Construct with :meth:`from_default_token` for the common case (reads the
    saved OAuth token from disk) or pass a pre-built :class:`YTMusic`
    instance for tests.

    The instance is *not* thread-safe — wrap it in your own lock if you must
    call it from multiple threads.
    """

    def __init__(self, *, ytm: YTMusic, account_hash: str) -> None:
        """Initialise from a pre-built :class:`ytmusicapi.YTMusic` instance."""
        self._ytm = ytm
        self.account_hash = account_hash

    @classmethod
    def from_default_token(cls, token_path: Path | None = None) -> YTMClient:
        """Alias of :meth:`from_default_credentials` kept for back-compat."""
        return cls.from_default_credentials(token_path=token_path)

    @classmethod
    def from_default_credentials(cls, token_path: Path | None = None) -> YTMClient:
        """Construct a client from whichever credential file is on disk.

        Auto-detects between browser-cookie auth and OAuth by file name.
        Browser auth wins ties (more recently modified) and takes priority
        when both files exist.

        Args:
            token_path: Optional explicit path to a credential file. The
                method (browser vs OAuth) is inferred from the filename.
                Defaults to whichever credential
                :func:`~ytm_organiser.auth.detect_active_credentials`
                returns.

        Raises:
            AuthError: If no credential is on disk; the caller should
                redirect the user to ``ytm-organiser auth login``.
        """
        # ytmusicapi is imported lazily so the rest of the package stays
        # importable in environments where it can't be loaded (sandboxed CI).
        from ytmusicapi import YTMusic  # noqa: PLC0415

        from ytm_organiser.auth import _method_for_path, build_oauth_client  # noqa: PLC0415

        if token_path is not None:
            method = _method_for_path(token_path)
            target = token_path
        else:
            active = detect_active_credentials()
            if active is None:
                msg = (
                    "no credentials found. Run `ytm-organiser auth login` "
                    "(or `auth login --oauth` for the device flow)."
                )
                raise AuthError(msg)
            method, target = active

        payload = load_token_payload(target)
        if payload is None:
            msg = f"credential file at {target} disappeared between detection and read."
            raise AuthError(msg)

        if method == "oauth":
            ytm = YTMusic(str(target), oauth_credentials=build_oauth_client())
        else:
            ytm = YTMusic(str(target))
        return cls(ytm=ytm, account_hash=_account_hash_from_payload(payload))

    # ------------------------------------------------------------------ #
    # Library reads                                                      #
    # ------------------------------------------------------------------ #

    def fetch_library_artists(self, limit: int = LIBRARY_FETCH_LIMIT) -> list[Artist]:
        """Return every artist in the user's library."""
        raw = self._call(self._ytm.get_library_artists, limit=limit)
        out: list[Artist] = []
        for item in raw:
            normalised = _normalise_artist_id(item.get("browseId"))
            if normalised is None:
                continue
            out.append(Artist(browse_id=normalised, name=str(item.get("artist", ""))))
        return out

    def fetch_library_albums(self, limit: int = LIBRARY_FETCH_LIMIT) -> list[Album]:
        """Return every album in the user's library."""
        raw = self._call(self._ytm.get_library_albums, limit=limit)
        result: list[Album] = []
        for item in raw:
            browse_id = item.get("browseId")
            if not browse_id:
                continue
            artists = item.get("artists") or []
            primary = artists[0] if artists else {}
            result.append(
                Album(
                    browse_id=str(browse_id),
                    name=str(item.get("title", "")),
                    artist_browse_id=_normalise_artist_id(primary.get("id")),
                    artist_name=str(primary.get("name")) if primary.get("name") else None,
                )
            )
        return result

    def fetch_library_songs(self, limit: int = LIBRARY_FETCH_LIMIT) -> list[Track]:
        """Return every track in the user's library."""
        raw = self._call(self._ytm.get_library_songs, limit=limit)
        result: list[Track] = []
        for item in raw:
            video_id = item.get("videoId")
            if not video_id:
                continue
            artists = item.get("artists") or []
            primary = artists[0] if artists else {}
            album = item.get("album") or {}
            result.append(
                Track(
                    video_id=str(video_id),
                    title=str(item.get("title", "")),
                    artist_browse_id=_normalise_artist_id(primary.get("id")),
                    artist_name=str(primary.get("name")) if primary.get("name") else None,
                    album_browse_id=(str(album.get("id")) if album.get("id") else None),
                    album_name=str(album.get("name")) if album.get("name") else None,
                    duration_s=(
                        int(item["duration_seconds"]) if item.get("duration_seconds") else None
                    ),
                )
            )
        return result

    # ------------------------------------------------------------------ #
    # Playlist reads                                                     #
    # ------------------------------------------------------------------ #

    def fetch_library_playlists(self) -> list[tuple[str, str]]:
        """Return ``[(playlist_id, title), ...]`` for every library playlist."""
        raw = self._call(self._ytm.get_library_playlists, limit=LIBRARY_FETCH_LIMIT)
        return [
            (str(item["playlistId"]), str(item.get("title", "")))
            for item in raw
            if item.get("playlistId")
        ]

    def fetch_playlist(self, playlist_id: str) -> RemotePlaylist:
        """Return the current contents of a YouTube Music playlist by ID."""
        raw = self._call(self._ytm.get_playlist, playlistId=playlist_id, limit=None)
        tracks_raw = raw.get("tracks") or []
        entries: list[RemotePlaylistEntry] = []
        for index, item in enumerate(tracks_raw):
            video_id = item.get("videoId")
            set_video_id = item.get("setVideoId")
            if not video_id or not set_video_id:
                continue
            entries.append(
                RemotePlaylistEntry(
                    video_id=str(video_id),
                    set_video_id=str(set_video_id),
                    position=index,
                    title=str(item.get("title", "")),
                    is_available=bool(item.get("isAvailable", True)),
                )
            )
        return RemotePlaylist(
            playlist_id=str(raw.get("id", playlist_id)),
            title=str(raw.get("title", "")),
            description=str(raw.get("description") or ""),
            entries=tuple(entries),
        )

    # ------------------------------------------------------------------ #
    # Playlist writes                                                    #
    # ------------------------------------------------------------------ #

    def create_playlist(
        self,
        *,
        title: str,
        description: str,
        privacy: str,
        video_ids: Iterable[str] | None = None,
    ) -> str:
        """Create a playlist and return its ID."""
        result = self._call(
            self._ytm.create_playlist,
            title=title,
            description=description,
            privacy_status=privacy,
            video_ids=list(video_ids) if video_ids else None,
        )
        if isinstance(result, dict):
            return str(result.get("playlistId") or result.get("id") or "")
        return str(result)

    def add_playlist_items(
        self,
        playlist_id: str,
        video_ids: Iterable[str],
    ) -> BatchResult:
        """Append tracks to a playlist. Returns a :class:`BatchResult`."""
        ids = tuple(video_ids)
        if not ids:
            return BatchResult(succeeded_video_ids=(), failed={})
        try:
            self._call(
                self._ytm.add_playlist_items,
                playlistId=playlist_id,
                videoIds=list(ids),
                duplicates=False,
            )
        except YTMClientError as exc:
            return BatchResult(succeeded_video_ids=(), failed={vid: str(exc) for vid in ids})
        return BatchResult(succeeded_video_ids=ids, failed={})

    def remove_playlist_items(
        self,
        playlist_id: str,
        entries: Iterable[tuple[str, str]],
    ) -> BatchResult:
        """Remove ``(video_id, set_video_id)`` pairs from a playlist."""
        pairs = tuple(entries)
        if not pairs:
            return BatchResult(succeeded_video_ids=(), failed={})
        payload = [
            {"videoId": video_id, "setVideoId": set_video_id} for video_id, set_video_id in pairs
        ]
        try:
            self._call(
                self._ytm.remove_playlist_items,
                playlistId=playlist_id,
                videos=payload,
            )
        except YTMClientError as exc:
            return BatchResult(
                succeeded_video_ids=(),
                failed={video_id: str(exc) for video_id, _ in pairs},
            )
        return BatchResult(succeeded_video_ids=tuple(v for v, _ in pairs), failed={})

    # ------------------------------------------------------------------ #
    # Plumbing                                                           #
    # ------------------------------------------------------------------ #

    def _call(self, func: Any, **kwargs: Any) -> Any:
        """Invoke a ytmusicapi method with retry/backoff.

        Wraps generic exceptions in :class:`YTMClientError`. Authentication
        failures bypass retries and propagate as :class:`AuthError`.
        """

        @retry(
            stop=stop_after_attempt(_MAX_ATTEMPTS),
            wait=wait_exponential(multiplier=_BACKOFF_BASE_SECONDS, max=_BACKOFF_CAP_SECONDS),
            retry=retry_if_exception_type(Exception),
            reraise=True,
        )
        def _attempt() -> Any:
            try:
                return func(**kwargs)
            except Exception as exc:
                if not _is_retryable(exc):
                    raise YTMClientError(f"{type(exc).__name__}: {exc}") from exc
                logger.debug("ytmusicapi call retrying after error: %s", exc)
                raise

        try:
            return _attempt()
        except RetryError as exc:
            cause = exc.last_attempt.exception()
            msg = f"YouTube Music API call exhausted retries: {cause}"
            raise RateLimitedError(msg) from cause
        except YTMClientError:
            raise
        except Exception as exc:  # pragma: no cover - belt and braces
            raise YTMClientError(str(exc)) from exc


def _cast_dict(value: Any) -> dict[str, Any]:
    """Narrow a value coming back from ytmusicapi to ``dict[str, Any]``.

    Internal helper used by callers that expect dict-shaped responses but
    receive ``Any`` from the untyped third-party API.
    """
    return cast(dict[str, Any], value)
