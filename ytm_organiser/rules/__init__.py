"""Rules subsystem: pydantic schema and ruamel-backed loader for ``rules.yaml``.

The :mod:`ytm_organiser.rules.schema` module is the single source of truth for
what a valid rules file looks like. The :mod:`ytm_organiser.rules.loader`
module wraps :mod:`ruamel.yaml` so error messages point at the offending line
in the user's file.
"""

from ytm_organiser.rules.loader import load_rules_file
from ytm_organiser.rules.schema import (
    AlbumRef,
    ArtistRef,
    Defaults,
    PlaylistRule,
    RuleEntry,
    RulesFile,
    TrackRef,
)

__all__ = [
    "AlbumRef",
    "ArtistRef",
    "Defaults",
    "PlaylistRule",
    "RuleEntry",
    "RulesFile",
    "TrackRef",
    "load_rules_file",
]
