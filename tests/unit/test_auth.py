"""Unit tests for credential detection and the auth method discriminator."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from ytm_organiser.auth import (
    _curl_to_headers,
    _method_for_path,
    _normalise_paste,
    delete_token,
    describe_token,
    detect_active_credentials,
)
from ytm_organiser.errors import AuthError
from ytm_organiser.paths import auth_token_path, browser_token_path


def _write_browser(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"cookie": "SAPISID=test123; rest=ignored", "x-goog-authuser": "0"}),
        encoding="utf-8",
    )


def _write_oauth(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "scope": "youtube",
                "token_type": "Bearer",
                "access_token": "ya29.test_access",
                "refresh_token": "1//test_refresh",
                "expires_in": 3600,
            }
        ),
        encoding="utf-8",
    )


class TestDetectActiveCredentials:
    def test_returns_none_when_no_files(self):
        assert detect_active_credentials() is None

    def test_returns_browser_when_only_browser_exists(self):
        _write_browser(browser_token_path())
        result = detect_active_credentials()
        assert result is not None
        method, path = result
        assert method == "browser"
        assert path == browser_token_path()

    def test_returns_oauth_when_only_oauth_exists(self):
        _write_oauth(auth_token_path())
        result = detect_active_credentials()
        assert result is not None
        method, path = result
        assert method == "oauth"
        assert path == auth_token_path()

    def test_prefers_more_recently_modified_when_both_exist(self):
        _write_oauth(auth_token_path())
        # Make the OAuth file older, then write browser file.
        old = time.time() - 3600
        os.utime(auth_token_path(), (old, old))
        _write_browser(browser_token_path())

        result = detect_active_credentials()
        assert result is not None
        method, _ = result
        assert method == "browser"

        # Flip: make browser older than oauth.
        os.utime(browser_token_path(), (old, old))
        _write_oauth(auth_token_path())  # rewrite to bump mtime
        result = detect_active_credentials()
        assert result is not None
        method, _ = result
        assert method == "oauth"


class TestMethodForPath:
    def test_browser_path_yields_browser(self):
        assert _method_for_path(browser_token_path()) == "browser"

    def test_oauth_path_yields_oauth(self):
        assert _method_for_path(auth_token_path()) == "oauth"


class TestDescribeToken:
    def test_returns_none_when_nothing_on_disk(self):
        assert describe_token() is None

    def test_browser_token_info_has_no_expiry(self):
        _write_browser(browser_token_path())
        info = describe_token()
        assert info is not None
        assert info.method == "browser"
        assert info.expires_at is None
        assert "cookie prefix" in info.account_label

    def test_oauth_token_info_computes_expiry_from_expires_in(self):
        _write_oauth(auth_token_path())
        info = describe_token()
        assert info is not None
        assert info.method == "oauth"
        assert info.expires_at is not None
        # expires_in was 3600 seconds; expiry should be > issued.
        assert info.expires_at > info.issued_at
        assert "token prefix" in info.account_label

    def test_describe_explicit_path_infers_method(self, tmp_path: Path):
        # Even when calling with a custom path, the *name* of the file
        # determines how it's interpreted.
        target = browser_token_path()
        _write_browser(target)
        info = describe_token(target)
        assert info is not None
        assert info.method == "browser"


class TestDeleteToken:
    def test_deletes_both_files_when_no_path_given(self):
        _write_browser(browser_token_path())
        _write_oauth(auth_token_path())
        assert delete_token() is True
        assert not browser_token_path().exists()
        assert not auth_token_path().exists()

    def test_deletes_only_the_one_present(self):
        _write_browser(browser_token_path())
        assert delete_token() is True
        assert not browser_token_path().exists()

    def test_returns_false_when_nothing_on_disk(self):
        assert delete_token() is False

    def test_explicit_path_deletes_only_that_file(self):
        _write_browser(browser_token_path())
        _write_oauth(auth_token_path())
        assert delete_token(auth_token_path()) is True
        # Browser file untouched.
        assert browser_token_path().exists()
        assert not auth_token_path().exists()


class TestNormalisePaste:
    def test_full_headers_passes_through(self):
        raw = (
            "Host: music.youtube.com\n"
            "cookie: SAPISID=abc; HSID=def\n"
            "x-goog-authuser: 0\n"
            "user-agent: Mozilla\n"
        )
        assert _normalise_paste(raw) == raw

    def test_cookie_header_case_insensitive_passes_through(self):
        raw = "Cookie: SAPISID=abc; HSID=def\nX-Goog-AuthUser: 0\n"
        assert _normalise_paste(raw) == raw

    def test_bare_cookie_string_gets_wrapped(self):
        out = _normalise_paste("SAPISID=abc; HSID=def; SSID=ghi")
        assert "cookie: SAPISID=abc; HSID=def; SSID=ghi" in out
        assert "x-goog-authuser: 0" in out

    def test_bare_cookie_string_trims_quotes_and_trailing_semicolon(self):
        # Chrome's Console copy sometimes wraps the value in quotes.
        out = _normalise_paste('"SAPISID=abc; HSID=def;"')
        assert "cookie: SAPISID=abc; HSID=def" in out

    def test_bare_cookie_with_newlines_is_flattened(self):
        out = _normalise_paste("SAPISID=abc;\nHSID=def;\nSSID=ghi")
        assert "cookie: SAPISID=abc; HSID=def; SSID=ghi" in out

    def test_empty_input_raises(self):
        with pytest.raises(AuthError, match="empty"):
            _normalise_paste("   \n  \n")

    def test_curl_command_with_continuation_lines(self):
        curl = (
            "curl 'https://music.youtube.com/youtubei/v1/browse' \\\n"
            "  -H 'accept: */*' \\\n"
            "  -H 'cookie: SAPISID=abc; __Secure-3PSID=xyz' \\\n"
            "  -H 'authorization: SAPISIDHASH 1_aaaa' \\\n"
            "  -H 'x-goog-authuser: 0'\n"
        )
        out = _normalise_paste(curl)
        assert "accept: */*" in out
        assert "cookie: SAPISID=abc; __Secure-3PSID=xyz" in out
        assert "authorization: SAPISIDHASH 1_aaaa" in out
        assert "x-goog-authuser: 0" in out

    def test_curl_with_double_quoted_headers(self):
        curl = 'curl "https://music.youtube.com/" -H "cookie: SAPISID=abc; HSID=def"'
        out = _normalise_paste(curl)
        assert "cookie: SAPISID=abc; HSID=def" in out

    def test_curl_with_separate_b_flag(self):
        # Older Chrome versions sometimes use -b for the cookie.
        curl = (
            "curl 'https://music.youtube.com/' -b 'SAPISID=abc; HSID=def' -H 'x-goog-authuser: 0'"
        )
        out = _normalise_paste(curl)
        assert "cookie: SAPISID=abc; HSID=def" in out
        assert "x-goog-authuser: 0" in out


class TestCurlToHeaders:
    def test_returns_none_for_non_curl(self):
        assert _curl_to_headers("just some random text") is None
        assert _curl_to_headers("cookie: foo") is None

    def test_extracts_headers_in_order(self):
        curl = "curl 'https://x' -H 'a: 1' -H 'b: 2' -H 'c: 3'"
        out = _curl_to_headers(curl)
        assert out == "a: 1\nb: 2\nc: 3"

    def test_long_form_header_flag(self):
        curl = "curl 'https://x' --header 'cookie: SAPISID=abc'"
        out = _curl_to_headers(curl)
        assert out == "cookie: SAPISID=abc"

    def test_b_flag_promoted_to_cookie_header(self):
        curl = "curl 'https://x' -b 'SAPISID=abc'"
        out = _curl_to_headers(curl)
        assert out == "cookie: SAPISID=abc"

    def test_existing_cookie_header_not_overridden(self):
        curl = "curl 'https://x' -H 'cookie: from-H' -b 'from-b'"
        out = _curl_to_headers(curl)
        assert "cookie: from-H" in out
        assert "from-b" not in out


@pytest.fixture(autouse=True)
def _isolated_paths(isolate_app_home: Path) -> None:
    """Auto-use the conftest's home isolation; nothing else needed here."""
    _ = isolate_app_home
