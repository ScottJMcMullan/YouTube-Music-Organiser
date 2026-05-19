"""Load and validate ``rules.yaml`` files.

Wraps :mod:`ruamel.yaml` for parsing and :class:`pydantic.ValidationError`
for validation. Errors surface with file path and (when possible) line/column
context so the user can jump straight to the offending entry in their editor.

The loader is intentionally one-way: it produces a typed
:class:`~ytm_organiser.rules.schema.RulesFile` for the planner. Writing
``rules.yaml`` is handled separately by the bootstrap module, which
round-trips through ruamel to preserve user comments.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from io import StringIO
from pathlib import Path

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError

from ytm_organiser.errors import ConfigError
from ytm_organiser.rules.schema import RulesFile

__all__ = ["load_rules_file", "parse_rules_yaml", "rules_file_hash"]


def _yaml() -> YAML:
    """Return a configured ruamel YAML instance in round-trip mode."""
    yaml = YAML(typ="rt")
    yaml.preserve_quotes = True
    yaml.width = 4096  # avoid surprise line-wrapping when we round-trip
    return yaml


def parse_rules_yaml(text: str, *, source: str = "<string>") -> RulesFile:
    """Parse a YAML string into a validated :class:`RulesFile`.

    Args:
        text: The full YAML document as a string.
        source: A label used in error messages (typically a file path).

    Returns:
        The validated rules file model.

    Raises:
        ConfigError: If the YAML is syntactically invalid or fails schema
            validation. The message is pre-formatted for direct display.
    """
    try:
        raw = _yaml().load(StringIO(text))
    except MarkedYAMLError as exc:
        mark = exc.problem_mark
        location = f"{source}:{mark.line + 1}:{mark.column + 1}" if mark else source
        msg = f"YAML syntax error at {location}: {exc.problem or exc!s}"
        raise ConfigError(msg) from exc

    if raw is None:
        raise ConfigError(f"{source}: rules file is empty")
    if not isinstance(raw, Mapping):
        raise ConfigError(f"{source}: top-level YAML must be a mapping (got {type(raw).__name__})")

    try:
        return RulesFile.model_validate(dict(raw))
    except ValidationError as exc:
        rendered = _render_validation_error(exc, source=source)
        raise ConfigError(rendered) from exc


def load_rules_file(path: Path) -> RulesFile:
    """Load and validate a ``rules.yaml`` file from disk.

    Args:
        path: Path to the rules file.

    Returns:
        The validated rules file model.

    Raises:
        ConfigError: If the file is missing, unreadable, or fails parsing/
            validation.
    """
    if not path.exists():
        msg = (
            f"rules file not found: {path}\n"
            "Hint: run `ytm-organiser init` to draft one, or create one by hand."
        )
        raise ConfigError(msg)

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"could not read {path}: {exc}") from exc

    return parse_rules_yaml(text, source=str(path))


def rules_file_hash(path: Path) -> str:
    """Return a short hex digest of the rules file contents.

    Used in :class:`~ytm_organiser.planner.SyncPlan` so a saved plan can be
    cross-checked against the rules file it was generated from. Truncated to
    16 hex chars — collision risk is irrelevant for our scale.
    """
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest[:16]


def _render_validation_error(exc: ValidationError, *, source: str) -> str:
    """Format a pydantic ValidationError as a multi-line message keyed by source."""
    lines = [f"{source}: rules file failed validation ({exc.error_count()} issue(s)):"]
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "<root>"
        lines.append(f"  - {loc}: {err['msg']}")
    return "\n".join(lines)
