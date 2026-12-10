"""Tests for :func:`ytm_organiser.bootstrap.runner.run_bootstrap` and its API call.

``_call_claude`` is replaced with a scripted fake, so no test reaches the
Anthropic API. The request-shape tests swap a fake ``anthropic`` module into
``sys.modules`` instead.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import Any

import pytest
from ytm_organiser.bootstrap import runner
from ytm_organiser.bootstrap.runner import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    run_bootstrap,
)
from ytm_organiser.errors import BootstrapError
from ytm_organiser.paths import proposals_dir

from tests.builders import artist, snapshot, track

VALID_YAML = """\
version: 1
playlists:
  Folk Metal:
    include:
      - artist: {id: UC_TheHu}
"""

INVALID_YAML = """\
version: 1
playlists:
  Folk Metal:
    include:
      - colour: purple
"""


def _reply(yaml_text: str, prose: str = "I grouped the folk metal.") -> str:
    return f"{prose}\n\n```yaml\n{yaml_text}```\n"


LIB = snapshot(
    artists=[artist("UC_TheHu", "The Hu")],
    tracks=[track("vid_wolf", "Wolf Totem", artist_browse_id="UC_TheHu")],
)


@pytest.fixture
def api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")


class _Sent(list[list[dict[str, Any]]]):
    """Messages sent to the fake ``_call_claude``, plus the replies still queued."""

    replies: list[str]


@pytest.fixture
def scripted(monkeypatch: pytest.MonkeyPatch) -> _Sent:
    sent = _Sent()
    sent.replies = []

    def _fake(_key: str, messages: list[dict[str, Any]], _model: str | None):
        sent.append(messages)
        return sent.replies.pop(0), {"input_tokens": 1000, "output_tokens": 200}

    monkeypatch.setattr(runner, "_call_claude", _fake)
    return sent


def _text(messages: list[dict[str, Any]]) -> str:
    return "\n".join(block["text"] for message in messages for block in message["content"])


class TestPreconditions:
    def test_requires_an_api_key(self, monkeypatch):
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        with pytest.raises(BootstrapError, match="ANTHROPIC_API_KEY"):
            run_bootstrap(snapshot=LIB)

    def test_requires_a_snapshot(self, api_key):
        with pytest.raises(BootstrapError, match="no library snapshot"):
            run_bootstrap()

    def test_refine_requires_a_previous_proposal(self, api_key):
        with pytest.raises(BootstrapError, match="no prior proposal"):
            run_bootstrap(snapshot=LIB, refine="stricter")


class TestRunBootstrap:
    def test_writes_the_proposal(self, api_key, scripted, capsys):
        scripted.replies.append(_reply(VALID_YAML))

        result = run_bootstrap(snapshot=LIB)

        assert "tokens to Claude" in capsys.readouterr().out
        assert result.proposal_path.parent == proposals_dir()
        assert result.proposal_path.read_text() == VALID_YAML.strip()
        assert result.explanation == "I grouped the folk metal."
        assert list(result.rules.playlists) == ["Folk Metal"]
        assert (result.input_tokens, result.output_tokens) == (1000, 200)

    def test_skip_confirmation_prints_nothing(self, api_key, scripted, capsys):
        scripted.replies.append(_reply(VALID_YAML))
        run_bootstrap(snapshot=LIB, skip_confirmation=True)
        assert capsys.readouterr().out == ""

    def test_refine_sends_the_previous_proposal(self, api_key, scripted):
        (proposals_dir() / "20261201T000000Z.yaml").write_text("version: 1\nplaylists: {}\n")
        scripted.replies.append(_reply(VALID_YAML))

        run_bootstrap(snapshot=LIB, refine="split by decade", skip_confirmation=True)

        text = _text(scripted[0])
        assert "playlists: {}" in text
        assert "split by decade" in text

    def test_invalid_yaml_is_sent_back_for_correction(self, api_key, scripted):
        scripted.replies.extend([_reply(INVALID_YAML), _reply(VALID_YAML)])

        result = run_bootstrap(snapshot=LIB, skip_confirmation=True)

        assert len(scripted) == 2
        retry = scripted[1]
        assert retry[-2]["role"] == "assistant"
        assert "failed validation" in _text(retry[-1:])
        assert list(result.rules.playlists) == ["Folk Metal"]

    def test_gives_up_after_the_retry_budget(self, api_key, scripted):
        scripted.replies.extend([_reply(INVALID_YAML)] * 3)
        with pytest.raises(BootstrapError, match="after 3 attempts"):
            run_bootstrap(snapshot=LIB, skip_confirmation=True)

    def test_reply_without_yaml_block_fails(self, api_key, scripted):
        scripted.replies.append("Sorry, I can't see a library.")
        with pytest.raises(BootstrapError, match="fenced YAML block"):
            run_bootstrap(snapshot=LIB, skip_confirmation=True)


class _FakeStream:
    def __init__(self, message: object) -> None:
        self.message = message

    def __enter__(self) -> _FakeStream:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def get_final_message(self) -> object:
        return self.message


class TestCallClaude:
    @pytest.fixture
    def requests(self, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        message = SimpleNamespace(
            stop_reason="end_turn",
            stop_details=None,
            content=[SimpleNamespace(type="text", text="hello")],
            usage=SimpleNamespace(input_tokens=5, output_tokens=7),
        )

        class _FakeAnthropic:
            def __init__(self, api_key: str) -> None:
                seen.append({"api_key": api_key})

                def _stream(**kwargs: Any) -> _FakeStream:
                    seen.append(kwargs)
                    return _FakeStream(message)

                self.beta = SimpleNamespace(messages=SimpleNamespace(stream=_stream))

        monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(Anthropic=_FakeAnthropic))
        return seen

    def test_request_shape(self, requests, monkeypatch):
        monkeypatch.delenv("YTM_ORGANISER_BOOTSTRAP_MODEL", raising=False)
        messages = [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]

        text, usage = runner._call_claude("sk-test", messages, None)

        assert (text, usage) == ("hello", {"input_tokens": 5, "output_tokens": 7})
        assert requests[0] == {"api_key": "sk-test"}
        request = requests[1]
        assert request["model"] == DEFAULT_MODEL
        assert request["max_tokens"] == DEFAULT_MAX_TOKENS
        assert request["output_config"] == {"effort": DEFAULT_EFFORT}
        assert request["fallbacks"] == "default"
        assert request["messages"] == messages
        assert request["system"][0]["cache_control"] == {"type": "ephemeral"}

    def test_model_override_from_environment(self, requests, monkeypatch):
        monkeypatch.setenv("YTM_ORGANISER_BOOTSTRAP_MODEL", "claude-sonnet-5-5")
        runner._call_claude("sk-test", [], None)
        assert requests[1]["model"] == "claude-sonnet-5-5"

    def test_explicit_model_wins(self, requests, monkeypatch):
        monkeypatch.setenv("YTM_ORGANISER_BOOTSTRAP_MODEL", "claude-sonnet-5-5")
        runner._call_claude("sk-test", [], "claude-haiku-5-5")
        assert requests[1]["model"] == "claude-haiku-5-5"
