# =============================================================================
# ARMOR-UPDATER - tests/test_open_rows.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What an update keeps, refuses and says: signed releases under a strict policy, local work and local files, linked data folders, published files, disk space, leftovers, the
lock, the categories, the status against the release that would be installed, services, installing from a bundle and the command line."""
from __future__ import annotations

import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from armor_updater import github_client, install, main, promotion, releases, safety, services, settings, signature, staging
from armor_updater.deploy_category import categorize_deployment_target
from armor_updater.github_client import RemoteStatus
from armor_updater.install import InstallResult, clone_or_pull, install_or_update, install_order
from armor_updater.registry import ProjectEntry
from armor_updater.result_text import localized_message
from armor_updater.signature import SignaturePolicy
from armor_updater.version_parse import Version
from test_install import entry, git
from test_releases import _head, _push, _remote, releases_layout  # noqa: F401 - the fixture
from test_signature import needs_ssh_keygen
from test_signed_tags import _signing_key, _tagged_remote

NAME = entry().name
LAYOUTS = ["checkout", "releases"]


@pytest.fixture(autouse=True)
def _own_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "settings.json")


def _installed(tmp_path: Path, monkeypatch, layout: str = "checkout") -> tuple[Path, Path, Path]:
    monkeypatch.setenv("ARMOR_UPDATER_LAYOUT", layout)
    _remote_repo, seed = _remote(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    assert clone_or_pull(entry(), workspace).ok
    (workspace / "ARMOR-COMMON").mkdir()   # every build of a batch needs it
    project = workspace / NAME
    git("config", "user.email", "contract@example.invalid", cwd=project)
    git("config", "user.name", "Contract", cwd=project)
    return seed, workspace, project


def _commit(seed: Path, name: str, text: str, message: str = "file") -> None:
    (seed / name).parent.mkdir(parents=True, exist_ok=True)
    (seed / name).write_text(text, encoding="utf-8")
    git("add", "-A", "-f", cwd=seed)
    git("commit", "-m", message, cwd=seed)
    git("push", "origin", "HEAD", cwd=seed)


def _ignore(project: Path, line: str) -> None:
    exclude = project / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


# ---- work and files of the person ------------------------------------------------------------------------------------------------------------------

def test_a_stash_stops_the_update(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    (project / "armor.project.json").write_text((project / "armor.project.json").read_text(encoding="utf-8") + "\n", encoding="utf-8")
    git("stash", cwd=project)
    _push(seed, "1.1.0")

    result = clone_or_pull(entry(), workspace)

    assert not result.ok and result.code == "local_work" and "stash" in result.message
    assert "stash" in localized_message("es", result)


def test_a_local_branch_with_commits_stops_the_update(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    git("checkout", "-b", "mine", cwd=project)
    (project / "own.txt").write_text("work", encoding="utf-8")
    git("add", "own.txt", cwd=project)
    git("commit", "-m", "mine", cwd=project)
    git("checkout", "-", cwd=project)
    _push(seed, "1.1.0")

    result = clone_or_pull(entry(), workspace)

    assert not result.ok and "local branch mine" in result.message


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("build", [True, False])
def test_an_ignored_local_file_is_never_overwritten_by_the_new_version(tmp_path, monkeypatch, layout, build):
    seed, workspace, project = _installed(tmp_path, monkeypatch, layout)
    _ignore(project, "config.json")
    (project / "config.json").write_text("MINE", encoding="utf-8")
    _commit(seed, "config.json", "FACTORY")

    result = clone_or_pull(entry(), workspace, verify_build=build)

    assert not result.ok and "config.json" in result.message, result.message
    assert (project / "config.json").read_text(encoding="utf-8") == "MINE"


def test_a_local_file_equal_to_the_new_one_is_no_clash(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    _ignore(project, "same.txt")
    (project / "same.txt").write_text("equal", encoding="utf-8")
    _commit(seed, "same.txt", "equal")

    assert clone_or_pull(entry(), workspace).ok


def test_commits_after_the_release_are_left_alone(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    (project / "later.txt").write_text("later", encoding="utf-8")
    git("add", "later.txt", cwd=project)
    git("commit", "-m", "later", cwd=project)
    head = _head(project)

    def never(*_args, **_kwargs):
        raise AssertionError("nothing has to be built")

    monkeypatch.setattr(install, "_run_build_script_at", never)
    result = clone_or_pull(entry(), workspace)

    assert result.ok and result.code == "already_contains", result.message
    assert _head(project) == head


def _link_folder(link: Path, target: Path) -> None:
    if os.name == "nt":
        releases.make_link(link, target)
    else:
        os.symlink(target, link, target_is_directory=True)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_linked_data_folder_stays_a_link(tmp_path, monkeypatch, layout):
    seed, workspace, project = _installed(tmp_path, monkeypatch, layout)
    disk = tmp_path / "other-disk"
    disk.mkdir()
    (disk / "users.json").write_text("users", encoding="utf-8")
    _ignore(project, "data")
    _link_folder(project / "data", disk)
    _push(seed, "1.1.0")

    result = clone_or_pull(entry(), workspace)

    assert result.ok, result.message
    assert releases.link_target(project / "data") is not None
    (project / "data" / "new.json").write_text("written after", encoding="utf-8")
    assert (disk / "new.json").is_file() and (disk / "users.json").read_text(encoding="utf-8") == "users"


@pytest.mark.parametrize("layout", LAYOUTS)
def test_published_versions_in_dist_follow_and_other_packages_keep_the_old_copy(tmp_path, monkeypatch, layout):
    seed, workspace, project = _installed(tmp_path, monkeypatch, layout)
    _ignore(project, "dist")
    (project / "dist" / "release-1.0.0").mkdir(parents=True)
    (project / "dist" / "release-1.0.0" / "x.zip").write_text("published", encoding="utf-8")
    (project / "dist" / "loose.zip").write_text("only here", encoding="utf-8")
    _ignore(project, "env")
    (project / "env").mkdir()
    (project / "env" / "site.env").write_text("settings", encoding="utf-8")
    _push(seed, "1.1.0")

    result = clone_or_pull(entry(), workspace)

    assert result.ok, result.message
    assert (project / "dist" / "release-1.0.0" / "x.zip").read_text(encoding="utf-8") == "published"
    assert (project / "env" / "site.env").is_file()
    assert "dist/loose.zip" in result.message
    install.clean_previous_copies(workspace, NAME)
    assert [p for p in (workspace / ".armor-updater").glob("**/loose.zip")], "the copy with the only package was deleted"


def test_no_update_starts_without_room(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    _push(seed, "1.1.0")
    head = _head(project)
    monkeypatch.setattr(safety.shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(10, 9, 1024))

    result = clone_or_pull(entry(), workspace)

    assert not result.ok and result.code == "no_space", result.message
    assert _head(project) == head and not list(workspace.glob(".*.update-*"))
    settings.save_settings(min_free_mb=0)
    assert safety.space_problem(workspace, project) is None


def test_what_a_cut_run_left_is_removed_and_nothing_else(tmp_path, monkeypatch):
    _seed, workspace, project = _installed(tmp_path, monkeypatch, "releases")
    staging_left = workspace / f".{NAME}.update-{'a' * 32}"
    staging_left.mkdir()
    own = workspace / ".my.update-notes"
    own.mkdir()
    half = releases.releases_directory(workspace, NAME) / "half"
    half.mkdir()
    releases.building_mark(half).write_text("", encoding="utf-8")

    results = install_or_update(entry(), workspace)

    assert all(r.ok for r in results), [r.message for r in results]
    assert not staging_left.exists() and not half.exists() and own.is_dir() and project.is_dir()


# ---- the lock ------------------------------------------------------------------------------------------------------------------------------------------

def test_two_updaters_cannot_both_take_over_a_leftover_lock(tmp_path):
    first, second = promotion.WorkspaceLock(tmp_path), promotion.WorkspaceLock(tmp_path)
    first.acquire()
    first.path.write_text(json.dumps({"pid": 999_999_999_999, "at": 0}), encoding="utf-8")   # looks like a leftover to anyone who only reads it
    with pytest.raises(promotion.WorkspaceBusy):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def test_a_lock_left_by_a_dead_updater_is_free_although_its_number_is_in_use(tmp_path):
    lock = promotion.WorkspaceLock(tmp_path)
    lock.path.parent.mkdir(parents=True)
    lock.path.write_text(json.dumps({"pid": os.getpid(), "at": lock._now(), "guard": True}), encoding="utf-8")

    with lock:
        pass


def test_a_damaged_lock_with_an_absurd_number_is_taken_over(tmp_path):
    lock = promotion.WorkspaceLock(tmp_path)
    lock.path.parent.mkdir(parents=True)
    lock.path.write_text('{"pid": 1e999, "at": 0}', encoding="utf-8")
    with lock:
        pass


# ---- order, categories, services -------------------------------------------------------------------------------------------------------------------------

def test_the_updater_is_installed_last():
    batch = [ProjectEntry(name, "python") for name in ("ARMOR-WATCH", "ARMOR-UPDATER", "ARMOR-VISION", "ARMOR-COMMON")]
    assert [e.name for e in install_order(batch)] == ["ARMOR-COMMON", "ARMOR-VISION", "ARMOR-WATCH", "ARMOR-UPDATER"]


@pytest.mark.parametrize("text,category", [
    ("iOS 16+", "mobile"),
    ("Wear OS 3+ watch paired with the phone", "mobile"),
    ("Android 8+", "mobile"),
    ("CM5 test bench (systemd) and any Docker host", "server"),
    ("CM5 test bench (systemd) or any computer", "server"),
    ("Raspberry Pi CM5 (tested); NVIDIA Jetson Orin NX (planned)", "server"),
    ("Any machine on the network being watched (a PC, the CM5, a Raspberry Pi); it reports to ARMOR-SERVER", "workstation"),
    ("Developer workstation and CI", "workstation"),
    ("Browser console served by its own static host or by the nginx of the container image", "browser"),
    ("ESP32-S3-ETH-PoE", "field-node"),
    ("Outdoor field nodes", "field-node"),
    ("All users and maintainers", "shared"),
])
def test_the_category_of_the_real_manifests(text, category):
    assert categorize_deployment_target(text) == category


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def test_a_service_that_stops_answering_is_said(tmp_path, monkeypatch):
    seed, workspace, _project = _installed(tmp_path, monkeypatch)
    _push(seed, "1.1.0")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    service = replace(entry(), service_port=server.server_address[1], service_health_path="/health", service_systemd_unit="armor-example.service")
    assert services.answers(service) is True
    real_build = install._run_build_script_at

    def build_and_stop_the_service(path, progress=None):
        server.shutdown()
        server.server_close()
        return real_build(path, progress=progress)

    monkeypatch.setattr(install, "_run_build_script_at", build_and_stop_the_service)

    results = install_or_update(service, workspace)

    assert [r.code for r in results if r.code] == ["service_down"], [r.message for r in results]


def test_a_service_has_to_be_restarted_and_the_check_can_be_switched_off(tmp_path, monkeypatch):
    seed, workspace, _project = _installed(tmp_path, monkeypatch)
    service = replace(entry(), service_systemd_unit="armor-example.service")
    _push(seed, "1.1.0")

    results = install_or_update(service, workspace)

    assert results[-1].code == "service_restart" and "unattended" in results[-1].message
    assert "armor-example.service" in localized_message("de", results[-1])
    settings.save_settings(service_check=False)
    assert services.name_of(service) == ""


# ---- signed releases ------------------------------------------------------------------------------------------------------------------------------------

def _release_channel(monkeypatch, tmp_path: Path, policy: SignaturePolicy) -> None:
    monkeypatch.setattr(install, "current_policy", lambda: policy)


@needs_ssh_keygen
def test_a_strict_policy_is_satisfied_by_the_signed_tag_and_a_refused_newer_release_is_named(tmp_path, monkeypatch):
    key, allowed = _signing_key(tmp_path)
    remote = _tagged_remote(tmp_path, key, tag="v1.0.0")
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote))
    strict = SignaturePolicy(required=True, allowed_signers_file=str(allowed), signers_sha256=signature.file_sha256(allowed), channel=signature.CHANNEL_RELEASE)
    _release_channel(monkeypatch, tmp_path, strict)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    result = clone_or_pull(entry(), workspace)
    assert result.ok, result.message

    seed = tmp_path / "newer"
    git("clone", str(remote), str(seed), cwd=tmp_path)
    git("config", "user.email", "contract@example.invalid", cwd=seed)
    git("config", "user.name", "Contract", cwd=seed)
    git("tag", "v9.0.0", cwd=seed)   # lightweight: not a signed release
    git("push", "origin", "v9.0.0", cwd=seed)

    again = clone_or_pull(entry(), workspace)

    assert again.ok and "v9.0.0" in again.skipped, again.message
    assert "v9.0.0" in localized_message("fr", again)


def test_a_moved_tag_is_named_as_such(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    git("tag", "v1.0.0", cwd=seed)
    git("push", "origin", "v1.0.0", cwd=seed)
    git("fetch", "--tags", cwd=project)
    _push(seed, "1.1.0")
    git("tag", "-f", "v1.0.0", cwd=seed)
    git("push", "-f", "origin", "v1.0.0", cwd=seed)
    _release_channel(monkeypatch, tmp_path, SignaturePolicy(signed_tags_only=False, channel=signature.CHANNEL_RELEASE))

    result = clone_or_pull(entry(), workspace)

    assert not result.ok and result.code == "tag_moved" and "v1.0.0" in result.message, result.message


def test_a_tag_withdrawn_at_the_origin_is_not_offered(tmp_path, monkeypatch):
    signers = tmp_path / "signers"
    signers.write_text("a@example.invalid ssh-ed25519 AAAA\n", encoding="utf-8")
    policy = SignaturePolicy(False, str(signers), False, signature.file_sha256(signers))

    def fake(_repo, *args):
        if args[0] == "tag":
            return 0, "v1.0.0 v2.0.0"
        if args[0] == "cat-file":
            return 0, "tag" if args[1] == "-t" else f"object a\ntype commit\ntag {args[-1].removeprefix('refs/tags/')}\n\nx"
        if args[0] == "-c":
            return 0, ""
        return 0, args[-1]

    monkeypatch.setattr(signature, "_git_text", fake)

    assert signature.scan_releases(tmp_path, policy)[1] == "v2.0.0"
    assert signature.scan_releases(tmp_path, policy, available={"v1.0.0"})[1] == "v1.0.0"


def test_the_state_compares_with_the_release_not_with_the_branch(tmp_path, monkeypatch):
    remote_repo, seed = _remote(tmp_path, monkeypatch)
    git("tag", "-a", "v1.0.0", "-m", "v1", cwd=seed)
    git("push", "origin", "v1.0.0", cwd=seed)
    released = _head(seed)
    _push(seed, "1.1.0")
    monkeypatch.setattr(github_client, "GITHUB_GIT_BASE", str(tmp_path))
    monkeypatch.setattr(github_client, "GITHUB_OWNER", ".")
    item = replace(entry(), name="remote.git")
    branch = RemoteStatus(entry=item, version=Version.from_string("1.1.0"), error=None)

    monkeypatch.setenv("ARMOR_UPDATER_CHANNEL", "release")
    found = github_client.released_status(branch)
    assert (str(found.version), found.commit) == ("1.0.0", released)
    monkeypatch.setenv("ARMOR_UPDATER_CHANNEL", "development")
    assert github_client.released_status(branch) is branch
    assert remote_repo.is_dir()


# ---- without Internet -------------------------------------------------------------------------------------------------------------------------------------

def test_a_project_is_installed_and_updated_from_a_bundle(tmp_path, monkeypatch, capsys):
    _remote_repo, seed = _remote(tmp_path, monkeypatch)
    bundle = tmp_path / "project.bundle"
    git("bundle", "create", str(bundle), "--all", "HEAD", cwd=seed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(tmp_path / "unreachable.git"))

    def no_network():
        raise AssertionError("GitHub must not be asked")

    monkeypatch.setattr(main, "discover_remote_projects", no_network)
    workspace = tmp_path / "workspace"
    (workspace / "ARMOR-COMMON").mkdir(parents=True)
    parser = main.build_parser()
    args = parser.parse_args(["install", NAME, "--workspace", str(workspace), "--bundle", str(bundle)])
    assert args.func(args) == 0, capsys.readouterr()

    _push(seed, "1.1.0")
    git("bundle", "create", str(bundle), "--all", "HEAD", cwd=seed)
    args = parser.parse_args(["update", NAME, "--workspace", str(workspace), "--bundle", str(bundle)])
    assert args.func(args) == 0, capsys.readouterr()
    assert json.loads((workspace / NAME / "armor.project.json").read_text(encoding="utf-8"))["version"] == "1.1.0"


# ---- the command line ---------------------------------------------------------------------------------------------------------------------------------------

def test_json_stays_one_object_whatever_the_children_write(tmp_path):
    script = tmp_path / "run.py"
    script.write_text(
        "import argparse, json, subprocess, sys\n"
        "from armor_updater import main\n"
        "def noisy(args, *, expect_installed, report):\n"
        "    print('python line')\n"
        "    subprocess.run([sys.executable, '-c', \"print('child line')\"], check=True)\n"
        "    return 0\n"
        "main._install_or_update_run = noisy\n"
        "sys.exit(main._install_or_update(argparse.Namespace(json=True, project='X'), expect_installed=True))\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(Path(main.__file__).parents[1])}

    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, env=env, check=True)

    assert json.loads(done.stdout)["ok"] is True
    assert "child line" in done.stderr


def test_notify_ends_with_an_error_when_github_did_not_answer(tmp_path, monkeypatch, capsys):
    seed, workspace, _project = _installed(tmp_path, monkeypatch)

    def down():
        raise RuntimeError("no network")

    monkeypatch.setattr(main, "discover_remote_projects", down)
    monkeypatch.setattr(main, "fetch_all", lambda entries: {})
    args = main.build_parser().parse_args(["notify", "--workspace", str(workspace)])

    assert args.func(args) == 2
    assert "could not be asked" in capsys.readouterr().err


def test_rollback_with_a_folder_in_use_explains_itself(tmp_path, monkeypatch, capsys):
    seed, workspace, _project = _installed(tmp_path, monkeypatch)
    _push(seed, "1.1.0")
    assert clone_or_pull(entry(), workspace).ok

    def in_use(*_args):
        raise PermissionError("the file is in use")

    monkeypatch.setattr(install, "rollback", in_use)
    args = main.build_parser().parse_args(["rollback", NAME, "--workspace", str(workspace)])

    assert args.func(args) == 1
    assert "could not be restored" in capsys.readouterr().err


def test_a_workspace_with_an_ampersand_in_its_name_installs_and_updates(tmp_path, monkeypatch):
    monkeypatch.setenv("ARMOR_UPDATER_LAYOUT", "releases")
    _remote_repo, seed = _remote(tmp_path, monkeypatch)
    workspace = tmp_path / "A&B"
    workspace.mkdir()
    first = clone_or_pull(entry(), workspace)
    assert first.ok, first.message + first.output
    _push(seed, "1.1.0")
    second = clone_or_pull(entry(), workspace)
    assert second.ok, second.message + second.output


def test_a_windows_script_is_run_by_name_in_its_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(install, "os", SimpleNamespace(name="nt"))   # only the module under test: pathlib must go on seeing the real system
    command = install._script_command(Path("build-test.bat"))
    assert command == ["cmd", "/c", ".\\build-test.bat"]


def test_the_local_data_of_a_plain_env_folder_is_not_taken_for_an_environment(tmp_path):
    (tmp_path / "env").mkdir()
    assert staging._is_build_output(tmp_path, "env/site.env") is False
    (tmp_path / "env" / "pyvenv.cfg").write_text("", encoding="utf-8")
    assert staging._is_build_output(tmp_path, "env/site.env") is True
    assert staging._is_build_output(tmp_path, "app/node_modules/x.js") is True


def test_a_result_that_left_releases_out_keeps_its_own_words_in_english():
    result = InstallResult(True, "up to date", skipped="v2.0.0 is not signed by a trusted key")
    assert "v2.0.0" in localized_message("en", result)


# ---- the edges of the helpers --------------------------------------------------------------------------------------------------------------------------

def test_the_newest_release_is_the_highest_number_and_the_commit_of_the_tag(monkeypatch):
    lines = f"{'a' * 40}\trefs/tags/v1.2.0\n{'b' * 40}\trefs/tags/v1.2.0^{{}}\n{'c' * 40}\trefs/tags/v1.10.0.1\n{'d' * 40}\trefs/tags/other\n"
    answer = {"code": 0, "out": lines}
    monkeypatch.setattr(github_client.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, answer["code"], stdout=answer["out"], stderr=""))
    assert github_client._newest_release("owner", "name") == ("1.10.0.1", "c" * 40)
    answer["out"] = f"{'a' * 40}\trefs/tags/v1.2.0\n{'b' * 40}\trefs/tags/v1.2.0^{{}}\n"
    assert github_client._newest_release("owner", "name") == ("1.2.0", "b" * 40)
    answer["out"] = ""
    assert github_client._newest_release("owner", "name") == ("", "")
    answer["code"] = 128
    assert github_client._newest_release("owner", "name") is None

    def missing(*_a, **_k):
        raise OSError("no git")

    monkeypatch.setattr(github_client.subprocess, "run", missing)
    assert github_client._newest_release("owner", "name") is None


@pytest.mark.parametrize("found,error", [(None, "could not be read"), (("", ""), "no release tag")])
def test_a_state_without_a_release_says_why(monkeypatch, found, error):
    monkeypatch.setenv("ARMOR_UPDATER_CHANNEL", "release")
    monkeypatch.setattr(github_client, "_newest_release", lambda owner, name: found)
    status = github_client.released_status(RemoteStatus(entry=entry(), version=Version(1, 0, 0)))
    assert status.version is None and error in status.error


def test_the_service_check_follows_the_environment_and_a_port_without_a_health_path(monkeypatch):
    listener = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Health)
    service = replace(entry(), service_port=listener.server_address[1])
    try:
        monkeypatch.setenv("ARMOR_UPDATER_SERVICE_CHECK", "0")
        assert services.enabled() is False and services.answers(service) is None and services.name_of(service) == ""
        monkeypatch.setenv("ARMOR_UPDATER_SERVICE_CHECK", "1")
        assert services.name_of(service) == f"port {service.service_port}" and services.answers(service) is True
    finally:
        listener.server_close()
    assert services.answers(service) is False


def test_a_link_that_cannot_be_recreated_is_refused_and_a_plain_file_is_no_link(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    (old / "data").mkdir(parents=True)
    (new / "data").mkdir(parents=True)
    staging._recreate_link(old, new, "data")   # not a link: nothing to do
    monkeypatch.setattr(staging, "_link_value", lambda path: str(tmp_path / "elsewhere") if path == old / "data" else None)
    assert staging._linked_part(old, "data/site.env") == "data"
    with pytest.raises(staging.DirtyCheckError, match="data"):
        staging._recreate_link(old, new, "data")


def test_a_clash_with_a_folder_is_refused_and_a_list_that_cannot_be_read_too(tmp_path, monkeypatch):
    seed, workspace, project = _installed(tmp_path, monkeypatch)
    _commit(seed, "folder/inside.txt", "new")
    git("fetch", "origin", cwd=project)
    (project / "folder").write_text("mine", encoding="utf-8")
    with pytest.raises(staging.DirtyCheckError, match="folder"):
        staging.refuse_clash(project, "FETCH_HEAD", project, ["folder"])
    staging.refuse_clash(project, "FETCH_HEAD", project, ["folder-not-there", "unrelated.txt"])
    staging.refuse_clash(project, "FETCH_HEAD", tmp_path / "nowhere", ["folder/inside.txt"])   # a local file that went away
    with pytest.raises(staging.DirtyCheckError, match="could not list"):
        staging.refuse_clash(project, "no-such-revision", project, [])


def test_a_bundle_that_cannot_be_read_or_holds_another_project_is_said(tmp_path, monkeypatch):
    _seed, _workspace, project = _installed(tmp_path, monkeypatch)
    nothing, error = main._entry_from_bundle(str(tmp_path / "absent.bundle"), NAME)
    assert nothing is None and "could not be read" in error
    bundle = tmp_path / "p.bundle"
    git("bundle", "create", str(bundle), "--all", cwd=project)
    nothing, error = main._entry_from_bundle(str(bundle), "ARMOR-OTHER")
    assert nothing is None and "ARMOR-OTHER" in error


def test_the_work_a_new_copy_would_lose_is_only_what_is_nowhere_else(tmp_path, monkeypatch):
    _seed, workspace, project = _installed(tmp_path, monkeypatch)
    git("branch", "published", cwd=project)
    assert safety.local_work(project) == ""
    settings.save_settings(min_free_mb="a lot")
    assert safety.min_free_mb() == safety.DEFAULT_MIN_FREE_MB
    assert safety.remove_leftovers(tmp_path / "no-workspace") == []


@pytest.mark.parametrize("code,detail,words", [
    (127, "", "could not be checked"),
    (1, "error: cannot run ssh-keygen: No such file or directory", "could not be checked"),
    (1, "Could not verify signature.", "is not signed by a trusted key"),
])
def test_a_tag_that_does_not_verify_says_whether_it_could_be_checked(tmp_path, monkeypatch, code, detail, words):
    signers = tmp_path / "signers"
    signers.write_text("a@example.invalid ssh-ed25519 AAAA\n", encoding="utf-8")
    policy = SignaturePolicy(False, str(signers), False, signature.file_sha256(signers))

    def fake(_repo, *args):
        if args[0] == "tag":
            return 0, "v1.0.0"
        if args[0] == "cat-file":
            return 0, "tag" if args[1] == "-t" else "object a\ntype commit\ntag v1.0.0\n\nx"
        return code, detail

    monkeypatch.setattr(signature, "_git_text", fake)
    skipped: list[str] = []

    sha, reason = signature.latest_signed_release(tmp_path, policy, None, skipped)

    assert sha is None and words in reason and words in skipped[0]


def test_a_tag_signed_with_another_kind_of_key_is_left_out(tmp_path, monkeypatch):
    signers = tmp_path / "signers"
    signers.write_text("a@example.invalid ssh-ed25519 AAAA\n", encoding="utf-8")
    policy = SignaturePolicy(False, str(signers), False, signature.file_sha256(signers))

    def fake(_repo, *args):
        if args[0] == "tag":
            return 0, "v1.0.0"
        return 0, "tag" if args[1] == "-t" else "object a\n\n-----BEGIN PGP SIGNATURE-----\n"

    monkeypatch.setattr(signature, "_git_text", fake)

    _sha, _reason, skipped = signature.scan_releases(tmp_path, policy)

    assert "not an SSH signature" in skipped[0]


def test_data_that_goes_away_or_lies_behind_a_link_is_not_copied(tmp_path, monkeypatch):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    monkeypatch.setattr(staging, "_real_untracked_paths", lambda _path: ["gone.txt", "linked/site.env"])
    monkeypatch.setattr(staging, "_linked_part", lambda _path, rel_path: "linked" if rel_path.startswith("linked") else None)
    recreated = []
    monkeypatch.setattr(staging, "_recreate_link", lambda _old, _new, rel_path: recreated.append(rel_path))

    assert staging._carry_over_local_data(old, new) == {}
    assert recreated == ["linked"] and not list(new.iterdir())


def test_a_first_install_does_not_start_without_room(tmp_path, monkeypatch):
    _remote(tmp_path, monkeypatch)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(safety.shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(10, 9, 1024))

    result = clone_or_pull(entry(), workspace)

    assert not result.ok and result.code == "no_space", result.message
    assert not (workspace / NAME).exists()


def test_a_removed_environment_takes_its_install_records_with_it(tmp_path):
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("", encoding="utf-8")
    (tmp_path / "x.egg-info").mkdir()
    (tmp_path / "__editable___x_finder.py").write_text("", encoding="utf-8")
    (tmp_path / "keep.txt").write_text("", encoding="utf-8")

    assert staging.remove_generated_environments(tmp_path) is True

    assert sorted(p.name for p in tmp_path.iterdir()) == ["keep.txt"]


@pytest.mark.parametrize("answer,words", [
    ((128, "fatal"), "could not be read"),
    ((0, "object a\ntype commit\n\nmessage"), "has no name"),
    ((0, "object a\ntype commit\ntag v0.9.0\n\nmessage"), "carries the signed name v0.9.0"),
])
def test_a_tag_without_its_own_signed_name_is_refused(tmp_path, monkeypatch, answer, words):
    monkeypatch.setattr(signature, "_git_text", lambda _repo, *_args: answer)
    assert words in signature.tag_name_refusal(tmp_path, "v1.0.0")
