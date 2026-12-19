# =============================================================================
# ARMOR-UPDATER - A step that hangs, a long wait asked by the server and local data that cannot be listed
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
from __future__ import annotations

import email.message
import os
import sys
import time
import urllib.error
from pathlib import Path

import pytest

from armor_updater import git_ops, github_client, staging


def _settings(monkeypatch, values):
    monkeypatch.setattr(git_ops, "load_settings", lambda: values)


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259                           # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return sys.platform != "linux"                     # on Linux a missing entry means the process has just ended


class TestTimeLimits:
    def test_git_and_build_have_their_own_limit(self, monkeypatch):
        _settings(monkeypatch, {})
        assert git_ops.step_timeout(["git", "fetch"]) == 600
        assert git_ops.step_timeout(["bash", "build-test.sh"]) == 3600

    def test_the_settings_change_it_and_zero_means_no_limit(self, monkeypatch):
        _settings(monkeypatch, {"git_timeout_s": 30, "build_timeout_s": 0})
        assert git_ops.step_timeout(["git", "clone"]) == 30
        assert git_ops.step_timeout(["cmd"]) is None

    @pytest.mark.parametrize("value", [-1, "10", True, None, [1]])
    def test_a_value_that_is_not_a_time_leaves_the_default(self, monkeypatch, value):
        _settings(monkeypatch, {"build_timeout_s": value})
        assert git_ops.step_timeout(["cmd"]) == 3600

    @pytest.mark.parametrize("capture", [True, False])
    def test_a_step_that_hangs_is_ended_with_what_it_started(self, monkeypatch, tmp_path: Path, capture):
        _settings(monkeypatch, {"build_timeout_s": 20})   # long enough for two interpreters to start on a busy machine
        pid_file = tmp_path / "grandchild-pid"
        grandchild = f"import os,time,pathlib; pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(600)"
        parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', {grandchild!r}]); print('started', flush=True); time.sleep(600)"
        started = time.monotonic()
        done = git_ops._run([sys.executable, "-c", parent], cwd=tmp_path, capture_output=capture)
        assert done.returncode == git_ops.TIMEOUT_EXIT
        assert time.monotonic() - started < 300
        assert "build_timeout_s" in done.stderr
        pid = int(pid_file.read_text())
        deadline = time.monotonic() + 60
        while _alive(pid) and time.monotonic() < deadline:
            time.sleep(0.5)
        assert not _alive(pid)

    def test_a_step_that_ends_in_time_gives_its_result(self, monkeypatch, tmp_path: Path):
        _settings(monkeypatch, {"build_timeout_s": 60})
        done = git_ops._run([sys.executable, "-c", "import sys; print('out'); sys.stderr.write('err'); sys.exit(3)"], cwd=tmp_path, capture_output=True)
        assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (3, "out", "err")


def _limited(retry_after: str) -> urllib.error.HTTPError:
    headers = email.message.Message()
    headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://example.invalid", 429, "slow down", headers, None)


class TestRetryAfter:
    def test_a_wait_of_a_day_is_not_slept_through(self):
        slept: list[float] = []

        def opener(request, timeout):
            raise _limited("86400")

        with pytest.raises(urllib.error.HTTPError) as caught:
            github_client._urlopen_with_retries(object(), timeout=1, opener=opener, sleep=slept.append)
        assert slept == []
        assert "try again at" in github_client.describe_http_error(caught.value)

    def test_a_short_wait_is_still_waited(self):
        slept: list[float] = []

        def opener(request, timeout):
            raise _limited("5")

        with pytest.raises(urllib.error.HTTPError):
            github_client._urlopen_with_retries(object(), timeout=1, opener=opener, sleep=slept.append)
        assert slept == [5.0, 5.0]

    def test_a_number_too_large_for_a_clock_is_still_an_answer(self):
        assert "longer than a clock" in github_client.describe_http_error(_limited("1e300"))


def test_local_data_that_cannot_be_listed_stops_the_update(tmp_path: Path):
    plain = tmp_path / "not-a-repository"
    plain.mkdir()
    (plain / "settings.json").write_text("{}", encoding="utf-8")
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    with pytest.raises(staging.DirtyCheckError, match="could not list the local data"):
        staging._carry_over_local_data(plain, candidate)
