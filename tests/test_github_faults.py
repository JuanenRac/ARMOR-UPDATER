# =============================================================================
# ARMOR-UPDATER - tests/test_github_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What the GitHub client does when the network, GitHub or a manifest misbehaves: one project that cannot be read becomes an 'unknown' row with the reason, never an exception that
ends the scan of all the others, and the hourly limit is told apart from a plain refusal. Nothing here reaches the network: the reading of a manifest is replaced."""
from __future__ import annotations

import email.message
import http.client
import json
import socket
import subprocess
import urllib.error

import pytest

from armor_updater import github_client
from armor_updater.registry import ProjectEntry


def http_error(code: int, **headers: str) -> urllib.error.HTTPError:
    message = email.message.Message()
    for key, value in headers.items():
        message[key.replace("_", "-")] = value
    return urllib.error.HTTPError("https://example.invalid/x", code, "refused", message, None)


def manifest_text(**changes) -> str:
    document = {
        "schema_version": "1.0", "ecosystem": "A.R.M.O.R.", "name": "ARMOR-EXAMPLE", "version": "1.2.3", "role": "service", "stack": "python", "technologies": ["Python"],
        "deployment_target": "The central server", "maturity": "functional", "family": "Example", "parent": None, "native_version": "1.2.3", "build": "x", "notes": "n",
    }
    document.update(changes)
    return json.dumps(document)


ENTRY = ProjectEntry("ARMOR-EXAMPLE", "python", "1.2.3")


def reading(monkeypatch, outcome):
    def read(owner, name, branch, token=""):
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome, "https://example.invalid/manifest"

    monkeypatch.setattr(github_client, "_read_manifest", read)


class TestDescribingAnHttpError:
    def test_the_hourly_limit_says_when_it_resets_and_how_to_raise_it(self):
        message = github_client.describe_http_error(http_error(403, X_RateLimit_Remaining="0", X_RateLimit_Reset="1800000000"))
        assert "rate limited by GitHub" in message and "GITHUB_TOKEN" in message and "2027" in message

    @pytest.mark.parametrize("reset", ["soon", "", "99999999999999999999", "99999999999", "-99999999999999"])
    def test_a_reset_time_that_cannot_be_read_falls_back_to_the_plain_code(self, reset):
        assert github_client.describe_http_error(http_error(429, X_RateLimit_Remaining="0", X_RateLimit_Reset=reset)) == "HTTP 429"

    def test_a_limit_without_a_reset_header_and_a_plain_refusal_say_only_the_code(self):
        assert github_client.describe_http_error(http_error(403, X_RateLimit_Remaining="0")) == "HTTP 403"
        assert github_client.describe_http_error(http_error(403)) == "HTTP 403"
        assert github_client.describe_http_error(http_error(404)) == "HTTP 404"

    def test_only_a_403_or_429_with_no_requests_left_is_the_hourly_limit(self):
        assert github_client.is_primary_rate_limited(http_error(429, X_RateLimit_Remaining="0"))
        assert not github_client.is_primary_rate_limited(http_error(404, X_RateLimit_Remaining="0"))
        assert not github_client.is_primary_rate_limited(http_error(403, X_RateLimit_Remaining="7"))

    @pytest.mark.parametrize(("code", "after", "expected"), [(403, "5", 5.0), (429, "0", 0.0), (429, "-3", None), (429, "later", None), (500, "5", None), (403, None, None)])
    def test_the_wait_asked_by_github_is_read_only_when_it_makes_sense(self, code, after, expected):
        headers = {} if after is None else {"Retry_After": after}
        assert github_client._retry_after_seconds(http_error(code, **headers)) == expected


class TestTheTipOfABranch:
    def completed(self, monkeypatch, **fields):
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], fields.get("returncode", 0), stdout=fields.get("stdout", ""), stderr=""))

    def test_the_commit_of_the_branch_is_read_from_the_listing(self, monkeypatch):
        sha = "a" * 40
        self.completed(monkeypatch, stdout=f"{'b' * 40}\trefs/heads/other\n{sha}\trefs/heads/main\n")
        assert github_client._remote_tip("JuanenRac", "ARMOR-EXAMPLE", "main") == sha

    @pytest.mark.parametrize("stdout", ["", "garbage", f"{'a' * 39}\trefs/heads/main\n", f"{'a' * 40}\trefs/heads/other\n"])
    def test_a_listing_without_the_branch_or_with_a_short_hash_gives_nothing(self, monkeypatch, stdout):
        self.completed(monkeypatch, stdout=stdout)
        assert github_client._remote_tip("JuanenRac", "ARMOR-EXAMPLE", "main") is None

    def test_a_listing_that_failed_gives_nothing(self, monkeypatch):
        self.completed(monkeypatch, returncode=128, stdout=f"{'a' * 40}\trefs/heads/main\n")
        assert github_client._remote_tip("JuanenRac", "ARMOR-EXAMPLE", "main") is None

    @pytest.mark.parametrize("error", [FileNotFoundError("git"), subprocess.TimeoutExpired("git", 20), PermissionError("denied")])
    def test_git_that_is_missing_or_too_slow_gives_nothing(self, monkeypatch, error):
        def fail(*_a, **_k):
            raise error

        monkeypatch.setattr(subprocess, "run", fail)
        assert github_client._remote_tip("JuanenRac", "ARMOR-EXAMPLE", "main") is None


class TestOneProject:
    def test_a_good_manifest_gives_its_version(self, monkeypatch):
        reading(monkeypatch, manifest_text())
        status = github_client._fetch_one(ENTRY)
        assert str(status.version) == "1.2.3" and status.error is None and status.manifest is not None

    def test_a_refusal_of_github_keeps_its_code_and_its_reason(self, monkeypatch):
        reading(monkeypatch, http_error(403, X_RateLimit_Remaining="0", X_RateLimit_Reset="1800000000"))
        status = github_client._fetch_one(ENTRY)
        assert status.version is None and status.http_status == 403 and "rate limited" in status.error

    def test_a_missing_project_is_a_404_row_not_an_exception(self, monkeypatch):
        reading(monkeypatch, http_error(404))
        status = github_client._fetch_one(ENTRY)
        assert status.http_status == 404 and status.error == "HTTP 404" and status.url

    def test_a_network_that_is_down_says_why(self, monkeypatch):
        reading(monkeypatch, urllib.error.URLError("Name or service not known"))
        assert "network error: Name or service not known" in github_client._fetch_one(ENTRY).error

    def test_a_timeout_says_how_long_it_waited(self, monkeypatch):
        reading(monkeypatch, TimeoutError())
        assert f"timed out after {github_client.REQUEST_TIMEOUT_S}s" in github_client._fetch_one(ENTRY).error

    @pytest.mark.parametrize("error", [ConnectionResetError("reset"), http.client.IncompleteRead(b"x"), http.client.RemoteDisconnected("closed")])
    def test_a_connection_cut_in_the_middle_is_a_row_with_the_reason(self, monkeypatch, error):
        reading(monkeypatch, error)
        status = github_client._fetch_one(ENTRY)
        assert status.version is None and status.error.startswith("OS/network error")

    def test_an_error_nobody_expected_is_still_only_a_row(self, monkeypatch):
        reading(monkeypatch, ValueError("surprise"))
        assert github_client._fetch_one(ENTRY).error == "unexpected error: ValueError: surprise"

    def test_a_manifest_that_does_not_validate_is_a_row_that_says_so(self, monkeypatch):
        reading(monkeypatch, manifest_text(version="not-a-version"))
        status = github_client._fetch_one(ENTRY)
        assert status.version is None and status.error.startswith("invalid project manifest")

    def test_a_manifest_of_another_project_is_refused(self, monkeypatch):
        reading(monkeypatch, manifest_text(name="ARMOR-OTHER"))
        assert "does not match expected repository" in github_client._fetch_one(ENTRY).error


class TestADiscoveredManifest:
    def test_a_repository_without_a_manifest_is_not_part_of_the_ecosystem(self, monkeypatch):
        reading(monkeypatch, http_error(404))
        assert github_client._fetch_discovered_manifest("JuanenRac", "NOT-ARMOR", "main") is None

    def test_another_status_is_an_error_that_names_the_repository(self, monkeypatch):
        reading(monkeypatch, http_error(500))
        with pytest.raises(RuntimeError, match="ARMOR-EXAMPLE: manifest HTTP 500"):
            github_client._fetch_discovered_manifest("JuanenRac", "ARMOR-EXAMPLE", "main")

    @pytest.mark.parametrize("error", [urllib.error.URLError("down"), TimeoutError("slow"), socket.timeout("slow"), OSError("broken"), http.client.HTTPException("bad")])
    def test_a_network_failure_is_an_error_that_names_the_repository(self, monkeypatch, error):
        reading(monkeypatch, error)
        with pytest.raises(RuntimeError, match="ARMOR-EXAMPLE: manifest lookup failed"):
            github_client._fetch_discovered_manifest("JuanenRac", "ARMOR-EXAMPLE", "main")

    def test_a_malformed_manifest_is_an_error_not_a_silent_skip(self, monkeypatch):
        reading(monkeypatch, "{not json")
        with pytest.raises(RuntimeError, match="invalid manifest"):
            github_client._fetch_discovered_manifest("JuanenRac", "ARMOR-EXAMPLE", "main")

    def test_a_manifest_of_another_ecosystem_is_an_error_that_names_the_field(self, monkeypatch):
        reading(monkeypatch, manifest_text(ecosystem="Other"))
        with pytest.raises(RuntimeError, match="ecosystem must be"):
            github_client._fetch_discovered_manifest("JuanenRac", "ARMOR-EXAMPLE", "main")

    def test_a_good_manifest_remembers_the_branch_it_was_read_from(self, monkeypatch):
        reading(monkeypatch, manifest_text())
        status = github_client._fetch_discovered_manifest("JuanenRac", "ARMOR-EXAMPLE", "develop")
        assert status.entry.default_branch == "develop" and str(status.version) == "1.2.3"
