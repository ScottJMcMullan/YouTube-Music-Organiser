"""Unit tests for ID normalisation in :mod:`ytm_organiser.ytm_client`.

Anything heavier (actual network round-trips, retry behaviour) is exercised
in integration tests that swap in a :class:`FakeYTMClient`. These tests
just lock down the small pure helpers that the wrapper exposes.
"""

from __future__ import annotations

import pytest
from ytm_organiser.ytm_client import _normalise_artist_id


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # The mismatch the bug fix targets: bare channel IDs (returned by
        # ytmusicapi from track-level `artists[].id`) become MPLAUC.
        ("UCFNxG4_kXlI7BvjNvVL_hVA", "MPLAUCFNxG4_kXlI7BvjNvVL_hVA"),
        ("UCHEdEk00phCybcsq05cOfqg", "MPLAUCHEdEk00phCybcsq05cOfqg"),
        # Already in the canonical form — passes through unchanged.
        ("MPLAUCFNxG4_kXlI7BvjNvVL_hVA", "MPLAUCFNxG4_kXlI7BvjNvVL_hVA"),
        # Whitespace gets trimmed.
        ("  UCabc123  ", "MPLAUCabc123"),
        # Empty / None / blank — drop the field.
        (None, None),
        ("", None),
        ("   ", None),
        # Unknown prefixes are left alone — we don't fabricate IDs.
        ("FCabcdef", "FCabcdef"),
    ],
)
def test_normalise_artist_id(raw: object, expected: str | None) -> None:
    assert _normalise_artist_id(raw) == expected
