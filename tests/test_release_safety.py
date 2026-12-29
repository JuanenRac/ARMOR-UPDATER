# =============================================================================
# ARMOR-UPDATER - tests/test_release_safety.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What an install, an update and a rollback must never get wrong in the releases layout: the build finds ARMOR-COMMON, going back works, nothing that was saved is deleted or
left behind, and an updater that updated itself still works on the same folder."""
from __future__ import annotations

import os
from pathlib import Path

from armor_updater import install, main, releases
from armor_updater.install import backup_summary, clean_previous_copies, clone_or_pull
from test_install import entry, git
from test_releases import _head, _push, _remote, releases_layout  # noqa: F401 - the fixture


def _installed(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    _remote_repo, seed = _remote(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert clone_or_pull(entry(), workspace).ok
    return seed, workspace


def test_the_build_is_told_where_armor_common_is(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    _remote_repo, seed = _remote(tmp_path, monkeypatch)
    monkeypatch.delenv("ARMOR_COMMON_DIR", raising=False)
    (seed / "build-test.sh").write_text('#!/usr/bin/env bash\ntest -f "${ARMOR_COMMON_DIR:-$(dirname "$0")/../ARMOR-COMMON}/marker"\n', encoding="utf-8", newline="\n")
    (seed / "build-test.bat").write_bytes(
        b'@echo off\r\nset "ROOT=%~dp0..\\ARMOR-COMMON"\r\nif defined ARMOR_COMMON_DIR set "ROOT=%ARMOR_COMMON_DIR%"\r\nif exist "%ROOT%\\marker" exit /b 0\r\nexit /b 1\r\n')
    git("add", "-A", cwd=seed)
    git("commit", "-m", "launcher", cwd=seed)
    git("push", "origin", "HEAD", cwd=seed)
    workspace = tmp_path / "workspace"
    (workspace / "ARMOR-COMMON").mkdir(parents=True)
    (workspace / "ARMOR-COMMON" / "marker").write_text("here", encoding="utf-8")

    result = clone_or_pull(entry(), workspace)

    assert result.ok, result.message + result.output


def test_the_rollback_command_goes_back_a_release(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    seed, workspace = _installed(tmp_path, monkeypatch)
    first = _head(workspace / entry().name)
    _push(seed, "1.1.0")
    assert clone_or_pull(entry(), workspace).ok
    assert backup_summary(workspace, entry().name)[0] == 1

    args = main.build_parser().parse_args(["rollback", entry().name, "--workspace", str(workspace)])

    assert args.func(args) == 0
    assert _head(workspace / entry().name) == first


def test_updating_again_after_going_back_never_deletes_the_data_of_the_newer_release(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    seed, workspace = _installed(tmp_path, monkeypatch)
    _push(seed, "1.1.0")
    assert clone_or_pull(entry(), workspace).ok
    (workspace / entry().name / "nuevo.json").write_text("saved on 1.1.0", encoding="utf-8")
    assert install.restore_previous_copy(workspace, entry().name).ok

    again = clone_or_pull(entry(), workspace)

    assert again.ok, again.message
    assert any(p.read_text(encoding="utf-8") == "saved on 1.1.0" for p in workspace.glob(".armor-updater/**/nuevo.json"))


def test_what_is_saved_while_the_new_release_builds_goes_into_it(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    seed, workspace = _installed(tmp_path, monkeypatch)
    project = workspace / entry().name
    (project / "users.json").write_text("old", encoding="utf-8")
    (project / "gone.json").write_text("to delete", encoding="utf-8")
    _push(seed, "1.1.0")
    real_build = install._run_build_script_at

    def build_while_the_program_keeps_saving(path, progress=None):
        (project / "users.json").write_text("newest value", encoding="utf-8")
        (project / "gone.json").unlink()
        return real_build(path, progress=progress)

    monkeypatch.setattr(install, "_run_build_script_at", build_while_the_program_keeps_saving)

    result = clone_or_pull(entry(), workspace)

    assert result.ok, result.message
    assert (project / "users.json").read_text(encoding="utf-8") == "newest value"
    assert not (project / "gone.json").exists()


def test_a_half_made_release_is_never_put_back_in_service(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    seed, workspace = _installed(tmp_path, monkeypatch)
    first = _head(workspace / entry().name)
    _push(seed, "1.1.0")
    assert clone_or_pull(entry(), workspace).ok
    half = releases.releases_directory(workspace, entry().name) / "half"
    half.mkdir()
    (half / "half").write_text("x", encoding="utf-8")
    os.utime(half, (4_000_000_000, 4_000_000_000))

    assert install.restore_previous_copy(workspace, entry().name).ok
    assert _head(workspace / entry().name) == first


def test_cleaning_deletes_the_previous_releases_the_summary_counts(tmp_path, monkeypatch, releases_layout):  # noqa: F811
    seed, workspace = _installed(tmp_path, monkeypatch)
    _push(seed, "1.1.0")
    assert clone_or_pull(entry(), workspace).ok

    assert clean_previous_copies(workspace, entry().name).params["count"] == "1"
    assert backup_summary(workspace, entry().name) == (0, 0)
    assert (workspace / entry().name / "build-test.sh").is_file()


def test_an_updater_that_updated_itself_keeps_working_on_the_same_folder(tmp_path):
    release = tmp_path / ".armor-updater" / "releases" / "ARMOR-UPDATER" / "0123456789ab"
    assert main._folder_of_the_projects(release) == tmp_path
    assert main._folder_of_the_projects(tmp_path / "ARMOR-UPDATER") == tmp_path
