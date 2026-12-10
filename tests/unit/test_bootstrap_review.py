"""Tests for proposal listing and adoption in :mod:`ytm_organiser.bootstrap.review`."""

from __future__ import annotations

import pytest
from ytm_organiser.bootstrap.review import accept_proposal, list_proposals
from ytm_organiser.errors import BootstrapError
from ytm_organiser.paths import proposals_dir


def _write(name: str, text: str) -> None:
    (proposals_dir() / name).write_text(text, encoding="utf-8")


def test_lists_proposals_oldest_first_and_skips_strays():
    _write("20261202T000000Z.yaml", "version: 1\nplaylists:\n  B:\n    include: []\n")
    _write("20261201T000000Z.yaml", "version: 1\nplaylists:\n  A:\n    include: []\n")
    _write("notes.yaml", "playlists: {}\n")

    proposals = list_proposals()

    assert [p.timestamp for p in proposals] == ["20261201T000000Z", "20261202T000000Z"]
    assert proposals[0].summary == "1 playlist(s): A"


def test_summary_stops_at_the_next_top_level_key():
    _write(
        "20261201T000000Z.yaml",
        "playlists:\n  A:\n    include: []\n  B:\n    include: []\nversion: 1\n  C:\n",
    )
    assert list_proposals()[0].summary == "2 playlist(s): A, B"


def test_summary_without_playlists():
    _write("20261201T000000Z.yaml", "version: 1\n")
    assert list_proposals()[0].summary == "(no playlists detected)"


def test_summary_of_unreadable_file():
    (proposals_dir() / "20261201T000000Z.yaml").mkdir()
    assert list_proposals()[0].summary == "(unreadable)"


def test_accept_rejects_malformed_timestamps(tmp_path):
    with pytest.raises(BootstrapError, match="not a valid proposal timestamp"):
        accept_proposal(timestamp="../../etc/passwd", destination=tmp_path / "rules.yaml")


def test_accept_lists_what_is_available(tmp_path):
    _write("20261201T000000Z.yaml", "version: 1\n")
    with pytest.raises(BootstrapError, match="Available proposals: 20261201T000000Z"):
        accept_proposal(timestamp="20261202T000000Z", destination=tmp_path / "rules.yaml")


def test_accept_creates_the_destination_folder(tmp_path):
    _write("20261201T000000Z.yaml", "version: 1\n")
    destination = tmp_path / "nested" / "rules.yaml"
    assert accept_proposal(timestamp="20261201T000000Z", destination=destination) == destination
    assert destination.read_text() == "version: 1\n"
