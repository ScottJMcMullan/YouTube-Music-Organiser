"""Unit tests for the rules schema and loader."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError
from ytm_organiser.errors import ConfigError
from ytm_organiser.rules.loader import load_rules_file, parse_rules_yaml
from ytm_organiser.rules.schema import (
    OnDuplicate,
    Privacy,
    RuleEntry,
    RulesFile,
    SortOrder,
)


class TestRuleEntry:
    def test_artist_only(self):
        entry = RuleEntry.model_validate({"artist": {"id": "UC1"}})
        assert entry.kind == "artist"
        assert entry.ref_id == "UC1"

    def test_album_only(self):
        entry = RuleEntry.model_validate({"album": {"id": "MPREb_1"}})
        assert entry.kind == "album"

    def test_track_only(self):
        entry = RuleEntry.model_validate({"track": {"id": "vid_1"}})
        assert entry.kind == "track"

    def test_empty_entry_rejected(self):
        with pytest.raises(ValidationError, match="exactly one"):
            RuleEntry.model_validate({})

    def test_multiple_kinds_rejected(self):
        with pytest.raises(ValidationError, match="exactly one"):
            RuleEntry.model_validate(
                {
                    "artist": {"id": "UC1"},
                    "track": {"id": "vid_1"},
                }
            )

    def test_unknown_field_in_ref_rejected(self):
        with pytest.raises(ValidationError, match="Extra"):
            RuleEntry.model_validate({"artist": {"id": "UC1", "wrong": True}})

    def test_empty_id_rejected(self):
        with pytest.raises(ValidationError):
            RuleEntry.model_validate({"artist": {"id": ""}})

    def test_display_falls_back_to_id(self):
        entry = RuleEntry.model_validate({"artist": {"id": "UC1"}})
        assert entry.display == "UC1"

    def test_display_uses_name_when_set(self):
        entry = RuleEntry.model_validate({"artist": {"id": "UC1", "name": "The Hu"}})
        assert entry.display == "The Hu"


class TestRulesFile:
    def test_minimal_valid_file(self):
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "fm": {
                        "title": "Folk Metal",
                        "include": [{"artist": {"id": "UC1"}}],
                    }
                },
            }
        )
        assert rf.version == 1
        assert rf.playlists["fm"].title == "Folk Metal"
        # Defaults populated.
        assert rf.defaults.on_duplicate is OnDuplicate.KEEP
        assert rf.defaults.sort is SortOrder.LIBRARY_ORDER

    def test_version_other_than_one_rejected(self):
        with pytest.raises(ValidationError):
            RulesFile.model_validate(
                {
                    "version": 2,
                    "playlists": {"fm": {"title": "F", "include": [{"artist": {"id": "U"}}]}},
                }
            )

    def test_empty_playlists_rejected(self):
        with pytest.raises(ValidationError, match="at least one playlist"):
            RulesFile.model_validate({"version": 1, "playlists": {}})

    def test_plain_english_keys_accepted(self):
        # Keys are now permissive — spaces, capitals, punctuation are fine.
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "Folk Metal!": {
                        "title": "Folk Metal!",
                        "include": [{"artist": {"id": "UC1"}}],
                    }
                },
            }
        )
        assert "Folk Metal!" in rf.playlists

    def test_empty_playlist_key_rejected(self):
        with pytest.raises(ValidationError):
            RulesFile.model_validate(
                {
                    "version": 1,
                    "playlists": {
                        "": {
                            "title": "F",
                            "include": [{"artist": {"id": "U"}}],
                        }
                    },
                }
            )

    def test_control_character_in_playlist_key_rejected(self):
        with pytest.raises(ValidationError):
            RulesFile.model_validate(
                {
                    "version": 1,
                    "playlists": {
                        "bad\nkey": {
                            "title": "F",
                            "include": [{"artist": {"id": "U"}}],
                        }
                    },
                }
            )

    def test_extra_top_level_field_rejected(self):
        with pytest.raises(ValidationError, match="Extra"):
            RulesFile.model_validate(
                {
                    "version": 1,
                    "playlists": {"fm": {"title": "F", "include": [{"artist": {"id": "U"}}]}},
                    "wat": "no",
                }
            )

    def test_effective_privacy_uses_defaults_when_unset(self):
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "fm": {"title": "F", "include": [{"artist": {"id": "U"}}]},
                },
            }
        )
        assert rf.effective_privacy("fm") is Privacy.PRIVATE

    def test_effective_title_defaults_to_key(self):
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "Folk Metal": {"include": [{"artist": {"id": "UC1"}}]},
                },
            }
        )
        assert rf.effective_title("Folk Metal") == "Folk Metal"
        assert rf.playlists["Folk Metal"].title is None

    def test_effective_title_uses_explicit_title_when_set(self):
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "Halo": {
                        "title": "Halo OST",
                        "include": [{"artist": {"id": "UC1"}}],
                    },
                },
            }
        )
        assert rf.effective_title("Halo") == "Halo OST"

    def test_effective_privacy_uses_per_playlist_override(self):
        rf = RulesFile.model_validate(
            {
                "version": 1,
                "playlists": {
                    "fm": {
                        "title": "F",
                        "privacy": "PUBLIC",
                        "include": [{"artist": {"id": "U"}}],
                    },
                },
            }
        )
        assert rf.effective_privacy("fm") is Privacy.PUBLIC


class TestParseRulesYaml:
    def test_full_example_parses(self):
        text = textwrap.dedent(
            """
            version: 1
            playlists:
              folk-metal:
                title: "Folk Metal"
                description: "Auto-managed"
                privacy: PRIVATE
                include:
                  - artist: { id: UC_TheHu, name: "The Hu" }
                  - album:  { id: MPREb_Slania, name: "Slania" }
                exclude:
                  - track:  { id: vid_cover }
            """
        )
        rf = parse_rules_yaml(text)
        pl = rf.playlists["folk-metal"]
        assert pl.title == "Folk Metal"
        assert pl.privacy is Privacy.PRIVATE
        assert pl.include[0].kind == "artist"
        assert pl.exclude[0].kind == "track"

    def test_yaml_syntax_error_surfaces_line_number(self):
        text = "version: 1\nplaylists:\n  fm:\n    title: 'unterminated"
        with pytest.raises(ConfigError, match="syntax error"):
            parse_rules_yaml(text, source="rules.yaml")

    def test_validation_error_lists_each_issue(self):
        text = textwrap.dedent(
            """
            version: 1
            playlists:
              fm:
                title: "FM"
                include:
                  - artist: { id: "" }
            """
        )
        with pytest.raises(ConfigError) as exc_info:
            parse_rules_yaml(text)
        assert "playlists.fm.include" in str(exc_info.value)

    def test_empty_file_rejected(self):
        with pytest.raises(ConfigError, match="empty"):
            parse_rules_yaml("")

    def test_top_level_non_mapping_rejected(self):
        with pytest.raises(ConfigError, match="must be a mapping"):
            parse_rules_yaml("- not a mapping")


class TestLoadRulesFile:
    def test_missing_file_gives_helpful_error(self, tmp_path: Path):
        target = tmp_path / "does_not_exist.yaml"
        with pytest.raises(ConfigError, match="not found"):
            load_rules_file(target)

    def test_loads_from_disk(self, tmp_path: Path):
        target = tmp_path / "rules.yaml"
        target.write_text(
            textwrap.dedent(
                """
                version: 1
                playlists:
                  fm:
                    title: "FM"
                    include:
                      - artist: { id: UC1 }
                """
            )
        )
        rf = load_rules_file(target)
        assert "fm" in rf.playlists
