"""Pydantic schema for ``rules.yaml``.

This module is the single source of truth for what a valid rules file looks
like. The :mod:`ytm_organiser.rules.loader` parses YAML into a plain dict
with :mod:`ruamel.yaml` and then validates it against :class:`RulesFile`
here. Field descriptions are picked up by ``mkdocstrings`` to auto-generate
the schema reference in :doc:`docs/rules-schema.md`.

YAML structure
--------------
::

    version: 1
    defaults:
      on_duplicate: keep
      sort: library_order

    playlists:
      folk-metal:
        title: "Folk Metal"
        privacy: PRIVATE
        include:
          - artist: { id: UCxxx, name: "The Hu" }
          - album:  { id: MPREb_xxx, name: "Slania" }
        exclude:
          - track:  { id: vid_abc, name: "Some Live Cover" }

Each entry under ``include``/``exclude`` is a single-key mapping. The key
chooses the rule kind (``artist`` / ``album`` / ``track``); the value carries
the identifier and optional display metadata. Matching is on identifier
only — names are hints for human readers and bootstrap output.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from ytm_organiser.models import IdStr

SCHEMA_VERSION: Literal[1] = 1
"""The currently supported ``rules.yaml`` schema version."""


PlaylistKey = Annotated[
    str,
    StringConstraints(
        min_length=1,
        max_length=100,
        # Reject ASCII control characters; everything else (including spaces
        # and Unicode) is fair game. ruamel.yaml will quote keys that need it.
        pattern=r"^[^\x00-\x1f\x7f]+$",
        strip_whitespace=True,
    ),
]
"""Type alias for playlist YAML keys.

Keys are human-readable identifiers — typically the same string as the
playlist's display title (e.g. ``Folk Metal``, ``Halo``, ``Chillwave 2024``).
They double as the stable handle the CLI uses for ``--playlist`` flags, so
keep them short and stable across refines. Names containing spaces or
shell metacharacters need quoting at the shell:
``ytm-organiser sync --playlist "Folk Metal"``.

Constraints: 1-100 characters, no ASCII control characters. Anything else
is permitted; ruamel.yaml round-trips quoted keys cleanly.
"""


class _Strict(BaseModel):
    """Base model that rejects unknown fields and trims string values.

    Catches typos in user-edited YAML (e.g. ``priacy`` instead of
    ``privacy``) at validation time rather than silently ignoring them.
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        frozen=True,
    )


class Privacy(StrEnum):
    """Privacy setting applied to a managed playlist on YouTube Music."""

    PRIVATE = "PRIVATE"
    UNLISTED = "UNLISTED"
    PUBLIC = "PUBLIC"


class OnDuplicate(StrEnum):
    """Behaviour when multiple rules pull the same track into one playlist."""

    KEEP = "keep"
    """Add once; record every matching rule in the trace. Default."""

    ERROR = "error"
    """Fail the planner with a :class:`~ytm_organiser.errors.PlanError`."""


class SortOrder(StrEnum):
    """Track ordering within a managed playlist after sync."""

    LIBRARY_ORDER = "library_order"
    """Order tracks by the order they appear in the user's library."""

    ALPHABETICAL = "alphabetical"
    """Order by track title, case-insensitive."""

    BY_ARTIST_THEN_ALBUM = "by_artist_then_album"
    """Group by artist, then by album, then by track number when known."""


class Defaults(_Strict):
    """Defaults applied to every playlist unless overridden in its block."""

    on_duplicate: OnDuplicate = Field(
        default=OnDuplicate.KEEP,
        description="What to do when several rules pull the same track into one playlist.",
    )
    sort: SortOrder = Field(
        default=SortOrder.LIBRARY_ORDER,
        description="How to order tracks within a managed playlist after sync.",
    )
    privacy: Privacy = Field(
        default=Privacy.PRIVATE,
        description="Default privacy for newly created playlists.",
    )


class ArtistRef(_Strict):
    """Reference to a YouTube Music artist.

    Examples:
        >>> ArtistRef(id="UCxxx", name="The Hu")
        ArtistRef(id='UCxxx', name='The Hu')
    """

    id: IdStr = Field(description="YTM browse ID (typically ``UC...``).")
    name: str | None = Field(
        default=None,
        description="Display name. Informational only; matching is on ``id``.",
    )


class AlbumRef(_Strict):
    """Reference to a YouTube Music album.

    Matches every track in the user's library whose ``album_browse_id``
    equals this ``id``. If the user only has some of the album's tracks, only
    those are added — :mod:`ytm_organiser` never fetches tracks they don't
    already have in their library.
    """

    id: IdStr = Field(description="YTM album browse ID (typically ``MPREb_...``).")
    name: str | None = Field(default=None, description="Display album title.")
    artist: str | None = Field(
        default=None,
        description="Display artist name. Informational only.",
    )


class TrackRef(_Strict):
    """Reference to a single playable track."""

    id: IdStr = Field(description="YouTube video ID for the track.")
    name: str | None = Field(default=None, description="Display title.")
    artist: str | None = Field(default=None, description="Display artist name.")


class RuleEntry(_Strict):
    """A single entry under ``include`` or ``exclude``.

    In YAML each entry is a single-key mapping selecting the rule kind::

        - artist: { id: UCxxx, name: "The Hu" }
        - album:  { id: MPREb_xxx }
        - track:  { id: vid_abc, name: "Wolf Totem" }

    Exactly one of ``artist``, ``album``, or ``track`` must be set.
    """

    artist: ArtistRef | None = None
    album: AlbumRef | None = None
    track: TrackRef | None = None

    @model_validator(mode="after")
    def _exactly_one_kind(self) -> Self:
        """Reject entries with zero or multiple rule kinds set."""
        present = [k for k in ("artist", "album", "track") if getattr(self, k) is not None]
        if len(present) == 0:
            msg = (
                "rule entry must have exactly one of "
                "'artist', 'album', or 'track'; got an empty mapping"
            )
            raise ValueError(msg)
        if len(present) > 1:
            joined = ", ".join(present)
            msg = f"rule entry must have exactly one of 'artist', 'album', or 'track'; got {joined}"
            raise ValueError(msg)
        return self

    @property
    def kind(self) -> Literal["artist", "album", "track"]:
        """Return the rule kind discriminator.

        Safe to call after validation — the validator above guarantees
        exactly one field is set.
        """
        if self.artist is not None:
            return "artist"
        if self.album is not None:
            return "album"
        return "track"

    @property
    def ref_id(self) -> str:
        """Return the underlying identifier regardless of kind."""
        if self.artist is not None:
            return self.artist.id
        if self.album is not None:
            return self.album.id
        assert self.track is not None
        return self.track.id

    @property
    def display(self) -> str:
        """Return a human-readable label for diff output and error messages."""
        if self.artist is not None:
            return self.artist.name or self.artist.id
        if self.album is not None:
            return self.album.name or self.album.id
        assert self.track is not None
        return self.track.name or self.track.id


class PlaylistRule(_Strict):
    """The rules block for a single managed playlist."""

    title: str | None = Field(
        default=None,
        min_length=1,
        max_length=150,
        description=(
            "Display title for the playlist on YouTube Music. Defaults to "
            "the playlist key when omitted — set it explicitly only when "
            "you want a title that differs from the key."
        ),
    )
    description: str = Field(
        default="",
        max_length=300,
        description="Optional playlist description.",
    )
    privacy: Privacy | None = Field(
        default=None,
        description="Privacy override. Falls back to ``defaults.privacy`` when unset.",
    )
    include: tuple[RuleEntry, ...] = Field(
        default=(),
        description="Rules that pull tracks into this playlist.",
    )
    exclude: tuple[RuleEntry, ...] = Field(
        default=(),
        description="Rules that block tracks from this playlist, beating any include.",
    )


class RulesFile(_Strict):
    """The top-level shape of ``rules.yaml``.

    Examples:
        >>> rf = RulesFile.model_validate({
        ...     "version": 1,
        ...     "playlists": {
        ...         "p": {
        ...             "title": "P",
        ...             "include": [{"artist": {"id": "UC1"}}],
        ...         }
        ...     },
        ... })
        >>> rf.version
        1
        >>> rf.playlists["p"].include[0].kind
        'artist'
    """

    version: Literal[1] = Field(
        description=(
            "Schema version. Currently always ``1``; bumped when an "
            "incompatible change to the YAML shape is introduced."
        ),
    )
    defaults: Defaults = Field(
        default_factory=Defaults,
        description="Defaults applied to every playlist when not overridden.",
    )
    playlists: dict[PlaylistKey, PlaylistRule] = Field(
        description="Managed playlists keyed by stable identifier.",
    )

    @model_validator(mode="after")
    def _at_least_one_playlist(self) -> Self:
        """Reject empty rules files; an empty rules.yaml is almost certainly a mistake."""
        if not self.playlists:
            msg = "rules file must declare at least one playlist under 'playlists:'"
            raise ValueError(msg)
        return self

    def effective_privacy(self, key: str) -> Privacy:
        """Return the resolved privacy setting for a playlist after defaults."""
        rule = self.playlists[key]
        return rule.privacy if rule.privacy is not None else self.defaults.privacy

    def effective_title(self, key: str) -> str:
        """Return the playlist's display title, falling back to the key.

        Callers should prefer this over ``rule.title`` directly because
        ``title`` is optional in the schema — when the user omits it, the
        key itself stands in.
        """
        rule = self.playlists[key]
        return rule.title if rule.title is not None else key
