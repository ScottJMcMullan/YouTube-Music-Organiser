"""Unit tests for how :mod:`ytm_organiser.bootstrap.runner` reads Claude's response."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from ytm_organiser.bootstrap.runner import DEFAULT_MAX_TOKENS, _read_response
from ytm_organiser.errors import BootstrapError


def _response(
    *blocks: SimpleNamespace,
    stop_reason: str = "end_turn",
    stop_details: SimpleNamespace | None = None,
) -> Any:
    return SimpleNamespace(
        content=list(blocks),
        stop_reason=stop_reason,
        stop_details=stop_details,
        usage=SimpleNamespace(input_tokens=1200, output_tokens=340),
    )


def _text(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


class TestReadResponse:
    def test_joins_text_blocks_and_skips_thinking(self):
        response = _response(
            SimpleNamespace(type="thinking", thinking=""),
            _text("```yaml\nplaylists: {}\n```"),
            _text("\nAll categorisations are confident."),
        )
        text, usage = _read_response(response)
        assert text == "```yaml\nplaylists: {}\n```\nAll categorisations are confident."
        assert usage == {"input_tokens": 1200, "output_tokens": 340}

    def test_refusal_raises_with_category(self):
        response = _response(
            stop_reason="refusal",
            stop_details=SimpleNamespace(category="cyber"),
        )
        with pytest.raises(BootstrapError, match="refusal category: cyber"):
            _read_response(response)

    def test_refusal_without_details_raises(self):
        response = _response(stop_reason="refusal")
        with pytest.raises(BootstrapError, match="refusal category: unspecified"):
            _read_response(response)

    def test_max_tokens_raises(self):
        response = _response(_text("```yaml\nplaylists:\n"), stop_reason="max_tokens")
        with pytest.raises(BootstrapError, match=f"{DEFAULT_MAX_TOKENS}-token limit"):
            _read_response(response)
