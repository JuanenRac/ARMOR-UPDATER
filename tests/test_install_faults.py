# =============================================================================
# ARMOR-UPDATER - tests/test_install_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Every refusal and every failure of `clone_or_pull`, one at a time, with git and the build replaced by a script that succeeds at everything except the one step a test breaks. What
a person must be able to rely on is the same in each: the message names the step, nothing half-made is left behind, and an installed project is never touched by a candidate that failed.
The base case (everything succeeds) is tried first so that each failure is known to come from the step that was broken and from nothing else."""
from __future__ import annotations

import subprocess
from dataclasses import make_dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from armor_updater import install
from armor_updater.install import InstallResult
from armor_updater.project_manifest import ManifestValidationError
from armor_updater.registry import ProjectEntry

SHA = "0123456789abcdef0123456789abcdef01234567"


def entry() -> ProjectEntry:
    return ProjectEntry("ARMOR-EXAMPLE", "python", "1.0.0")


def policy(**changes):
    values = dict(channel="development", required=False, signed_tags_only=False, registry_required=False, registry_file="")
    values.update(changes)
    return make_dataclass("Policy", list(values))(**values)   # a dataclass, like the real policy


class Script:
    """git and the build as a script: every command succeeds unless its git sub-command is in `fail`."""

    def __init__(self, monkeypatch, workspace: Path) -> None:
        self.workspace = workspace
        self.fail: dict[str, int] = {}
        self.commands: list[list[str]] = []
        self.manifests = {"HEAD": SimpleNamespace(version="1.0.0", requires=()), "FETCH_HEAD": SimpleNamespace(version="1.1.0", requires=())}
        self.revisions = {"HEAD": "a" * 40, "FETCH_HEAD": SHA, SHA: SHA}
        self.build = InstallResult(True, "build-test.sh completed successfully.", "built")
        monkeypatch.setattr(install, "_run", self._run)
        monkeypatch.setattr(install, "current_policy", lambda: policy())
        monkeypatch.setattr(install, "verify_revision", lambda *a: None)
        monkeypatch.setattr(install, "verify_range", lambda *a: None)
        monkeypatch.setattr(install, "_unsigned_commit", lambda *a: "")
        monkeypatch.setattr(install, "_manifest_from_revision", lambda _path, revision, _entry: self.manifests[revision if revision in self.manifests else "FETCH_HEAD"])
        monkeypatch.setattr(install, "_rev_parse", lambda _path, revision: self.revisions.get(revision, SHA))
        monkeypatch.setattr(install, "_tracked_dirty_paths", lambda _path: [])
        monkeypatch.setattr(install, "_wrong_branch_message", lambda _path, _entry: "")
        monkeypatch.setattr(install, "_run_build_script_at", lambda _path, progress=None: self.build)
        monkeypatch.setattr(install, "wants_releases", lambda *a: False)
        monkeypatch.setattr(install, "in_service", lambda *a: None)
        monkeypatch.setattr(install, "github_repo_url", lambda _entry: "https://example.invalid/ARMOR-EXAMPLE.git")
        monkeypatch.setattr(install, "remove_generated_environments", lambda _path: False)
        monkeypatch.setattr(install, "forget_build_trees", lambda _path: None)
        monkeypatch.setattr(install, "_carry_over_local_data", lambda *a, **k: None)
        monkeypatch.setattr(install, "prune_backups", lambda *a: [])
        monkeypatch.setattr(install, "refuse_clash", lambda *a: None)
        monkeypatch.setattr(install, "_local_data_files", lambda _path: {})
        monkeypatch.setattr(install, "refresh_local_data", lambda *a, **k: 0)
        monkeypatch.setattr(install, "_keep_published", lambda *a: [])

    def _run(self, cmd, cwd, *, capture_output=False):
        self.commands.append(list(cmd))
        sub = cmd[1] if cmd[0] == "git" else cmd[0]
        if sub in self.fail:
            return subprocess.CompletedProcess(cmd, self.fail[sub], stdout="", stderr=f"{sub} said no")
        if sub == "merge-base":   # the installation does not already contain the candidate
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="")
        if sub == "clone":
            Path(cmd[-1]).mkdir(parents=True, exist_ok=True)
            (Path(cmd[-1]) / "new.txt").write_text("new", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    def ran(self, sub: str) -> bool:
        return any(c[0] == "git" and c[1] == sub for c in self.commands)


@pytest.fixture
def script(monkeypatch, tmp_path):
    return Script(monkeypatch, tmp_path)


def installed(tmp_path: Path) -> Path:
    path = tmp_path / "ARMOR-EXAMPLE"
    (path / ".git").mkdir(parents=True)
    (path / "old.txt").write_text("old", encoding="utf-8")
    return path


def no_leftovers(tmp_path: Path) -> bool:
    return not [p for p in tmp_path.iterdir() if p.name.startswith(".ARMOR-EXAMPLE.")]


class TestAFreshInstall:
    def test_when_everything_succeeds_the_project_is_installed_and_nothing_is_left_beside_it(self, script, tmp_path):
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok, result.message
        assert (tmp_path / "ARMOR-EXAMPLE" / "new.txt").is_file()
        assert no_leftovers(tmp_path)

    def test_a_clone_that_fails_is_reported_with_its_exit_code(self, script, tmp_path):
        script.fail["clone"] = 128
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "git clone failed (exit 128)" in result.message
        assert not (tmp_path / "ARMOR-EXAMPLE").exists() and no_leftovers(tmp_path)

    def test_the_release_channel_without_a_signed_release_installs_nothing(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (None, "no tag is signed"))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "no tag is signed" in result.message
        assert not (tmp_path / "ARMOR-EXAMPLE").exists() and no_leftovers(tmp_path)

    def test_a_signed_release_that_the_registry_does_not_list_is_refused(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (SHA, "v1.1.0"))
        monkeypatch.setattr(install, "_registry_refusal", lambda *_a: "v1.1.0 is not in the registry")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "not in the registry" in result.message
        assert no_leftovers(tmp_path)

    def test_a_signed_release_that_cannot_be_checked_out_is_reported(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (SHA, "v1.1.0"))
        script.fail["reset"] = 1
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "could not check out the signed release v1.1.0 (exit 1)" in result.message
        assert no_leftovers(tmp_path)

    def test_a_signed_release_is_checked_out_by_its_commit_and_installed(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (SHA, "v1.1.0"))
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok, result.message
        assert ["git", "reset", "--hard", "--quiet", SHA] in script.commands

    def test_a_clone_the_signature_policy_refuses_is_removed(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "verify_revision", lambda *a: "the commit is not signed by an allowed key")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "not signed by an allowed key" in result.message
        assert no_leftovers(tmp_path)

    def test_a_manifest_that_does_not_validate_is_removed_with_its_clone(self, script, monkeypatch, tmp_path):
        def invalid(_path, _revision, _entry):
            raise ManifestValidationError("name does not match")

        monkeypatch.setattr(install, "_manifest_from_revision", invalid)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "failed manifest validation: name does not match" in result.message
        assert no_leftovers(tmp_path)

    def test_a_project_that_needs_another_one_that_is_missing_is_refused_before_anything_is_built(self, script, tmp_path):
        script.manifests["HEAD"] = SimpleNamespace(version="1.0.0", requires=("ARMOR-COMMON",))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "requires_missing"
        assert no_leftovers(tmp_path)

    def test_a_build_that_fails_leaves_no_project_and_no_staging_folder(self, script, tmp_path):
        script.build = InstallResult(False, "build-test.sh exited with code 3", "log of the build")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "the build failed, so ARMOR-EXAMPLE was not installed" in result.message
        assert result.output == "log of the build"
        assert not (tmp_path / "ARMOR-EXAMPLE").exists() and no_leftovers(tmp_path)

    def test_a_folder_that_appears_while_the_clone_is_built_is_never_replaced(self, script, monkeypatch, tmp_path):
        def appears(_path, progress=None):
            (tmp_path / "ARMOR-EXAMPLE").mkdir()
            return script.build

        monkeypatch.setattr(install, "_run_build_script_at", appears)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "appeared while cloning - not replacing it" in result.message
        assert no_leftovers(tmp_path)

    def test_without_a_build_the_clone_is_promoted_as_it_is(self, script, tmp_path):
        result = install.clone_or_pull(entry(), tmp_path, verify_build=False)
        assert result.ok and "after a verified build" not in result.message
        assert not [c for c in script.commands if c[0] != "git"]

    def test_a_rebuilt_environment_that_fails_turns_the_install_into_a_failure_that_says_so(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "remove_generated_environments", lambda _path: True)
        monkeypatch.setattr(install, "_rebuild_environment", lambda *_a: InstallResult(False, "the environment could not be rebuilt", "pip said no"))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "the environment could not be rebuilt" in result.message and result.output == "pip said no"

    def test_a_rebuilt_environment_that_works_is_part_of_the_message(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "remove_generated_environments", lambda _path: True)
        monkeypatch.setattr(install, "_rebuild_environment", lambda *_a: InstallResult(True, "environment rebuilt"))
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and result.message.endswith("environment rebuilt")

    def test_an_unsigned_revision_is_installed_with_a_warning_when_the_policy_only_warns(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "_unsigned_commit", lambda *a: "0123456789ab")
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and result.unsigned == "0123456789ab" and "is not signed" in result.message
        assert result.params == {"project": "ARMOR-EXAMPLE", "commit": "0123456789ab"}


class TestAFreshInstallInTheReleasesLayout:
    @pytest.fixture(autouse=True)
    def _layout(self, script, monkeypatch):
        monkeypatch.setattr(install, "wants_releases", lambda *a: True)

    def test_a_staging_folder_that_cannot_be_renamed_into_its_release_folder_installs_nothing(self, script, monkeypatch, tmp_path):
        real = Path.rename

        def refuse(self, target):
            if self.name.startswith(".ARMOR-EXAMPLE.clone-"):
                raise OSError("in use")
            return real(self, target)

        monkeypatch.setattr(Path, "rename", refuse)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "could not prepare the release folder (in use); nothing was installed" in result.message
        assert no_leftovers(tmp_path)

    def test_a_release_that_cannot_be_put_in_service_is_returned_as_it_is(self, script, monkeypatch, tmp_path):
        failed = InstallResult(False, "could not put the new release in service (no right to make a link)", code="layout_unavailable")
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: failed)
        assert install.clone_or_pull(entry(), tmp_path) is failed

    def test_a_release_that_fails_its_check_after_the_switch_is_taken_out_of_service(self, script, monkeypatch, tmp_path):
        refusal = InstallResult(False, "the new release failed its check", code="rolled_back")
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: (None,))
        monkeypatch.setattr(install, "_check_after_switch", lambda *a, **k: refusal)
        assert install.clone_or_pull(entry(), tmp_path) is refusal

    def test_a_release_that_passes_its_check_is_installed_and_the_message_says_so(self, script, monkeypatch, tmp_path):
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: (None,))
        monkeypatch.setattr(install, "_check_after_switch", lambda *a, **k: None)
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and "Installed" in result.message and "(v1.0.0) after a verified build" in result.message


class TestAnUpdate:
    def test_a_folder_that_is_not_a_checkout_is_not_touched(self, script, tmp_path):
        (tmp_path / "ARMOR-EXAMPLE").mkdir()
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "isn't a git checkout" in result.message

    def test_an_installed_manifest_that_does_not_validate_stops_the_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)

        def invalid(_path, _revision, _entry):
            raise ManifestValidationError("no version")

        monkeypatch.setattr(install, "_manifest_from_revision", invalid)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "installed checkout failed manifest validation: no version" in result.message

    def test_a_status_that_cannot_be_read_stops_the_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)

        def broken(_path):
            raise install.DirtyCheckError("git status failed")

        monkeypatch.setattr(install, "_tracked_dirty_paths", broken)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.message == "git status failed"

    def test_more_than_five_edited_files_are_counted_and_not_all_listed(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "_tracked_dirty_paths", lambda _path: [f"f{i}.py" for i in range(8)])
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "f4.py (+3 more)" in result.message and "f5.py" not in result.message

    def test_a_branch_other_than_the_expected_one_stops_the_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "_wrong_branch_message", lambda _path, _entry: "the checkout is on the branch 'work'")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "branch 'work'" in result.message

    def test_a_fetch_that_fails_says_the_remote_may_be_unavailable(self, script, tmp_path):
        installed(tmp_path)
        script.fail["fetch"] = 128
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "git fetch failed (exit 128)" in result.message and result.output == "fetch said no"

    def test_the_tags_are_fetched_when_the_policy_needs_a_signed_tag(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "current_policy", lambda: policy(signed_tags_only=True))
        install.clone_or_pull(entry(), tmp_path, verify_build=False)
        assert ["git", "fetch", "--tags", "origin", "HEAD"] in script.commands

    def test_the_release_channel_without_a_signed_release_does_not_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (None, "no tag is signed"))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "no signed release to update to: no tag is signed" in result.message

    def test_a_release_that_the_registry_does_not_list_does_not_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "current_policy", lambda: policy(channel=install.CHANNEL_RELEASE))
        monkeypatch.setattr(install, "latest_signed_release", lambda *_a: (SHA, "v1.1.0"))
        monkeypatch.setattr(install, "_registry_refusal", lambda *_a: "v1.1.0 is not in the registry")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "not in the registry" in result.message

    def test_a_range_of_commits_the_policy_refuses_does_not_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "verify_range", lambda *a: "one commit of the range is not signed")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "signature_refused" and "one commit of the range" in result.message

    def test_a_candidate_manifest_that_does_not_validate_does_not_update(self, script, monkeypatch, tmp_path):
        installed(tmp_path)

        def invalid(_path, revision, _entry):
            if revision == "HEAD":
                return script.manifests["HEAD"]
            raise ManifestValidationError("the name is another one")

        monkeypatch.setattr(install, "_manifest_from_revision", invalid)
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "remote candidate failed manifest validation: the name is another one" in result.message

    def test_a_candidate_that_needs_a_missing_project_does_not_update(self, script, tmp_path):
        installed(tmp_path)
        script.manifests["FETCH_HEAD"] = SimpleNamespace(version="1.1.0", requires=("ARMOR-COMMON",))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and result.code == "requires_missing"

    def test_a_candidate_that_resolves_to_no_commit_does_not_update(self, script, tmp_path):
        installed(tmp_path)
        script.revisions[SHA] = ""
        script.revisions["FETCH_HEAD"] = ""
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "could not resolve the fetched candidate to a real commit" in result.message

    def test_the_commit_that_is_already_installed_changes_nothing(self, script, tmp_path):
        installed(tmp_path)
        script.revisions["FETCH_HEAD"] = script.revisions["HEAD"]
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and "already up to date" in result.message
        assert not script.ran("merge") and not script.ran("clone")

    def test_a_pull_without_a_build_that_cannot_fast_forward_says_why(self, script, tmp_path):
        installed(tmp_path)
        script.fail["merge"] = 1
        result = install.clone_or_pull(entry(), tmp_path, verify_build=False)
        assert not result.ok and "git merge --ff-only failed (exit 1)" in result.message and "diverged" in result.message

    def test_a_pull_without_a_build_fast_forwards_in_place(self, script, tmp_path):
        installed(tmp_path)
        result = install.clone_or_pull(entry(), tmp_path, verify_build=False)
        assert result.ok and result.message.startswith("Pulled latest into")

    def test_a_staging_clone_that_fails_leaves_the_installation_alone(self, script, tmp_path):
        path = installed(tmp_path)
        script.fail["clone"] = 1
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "could not create a staging clone for verification (exit 1)" in result.message
        assert (path / "old.txt").is_file() and no_leftovers(tmp_path)

    def test_a_staging_clone_whose_upstream_cannot_be_restored_leaves_the_installation_alone(self, script, tmp_path):
        path = installed(tmp_path)
        script.fail["remote"] = 1
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "could not restore the real upstream remote on the staging clone (exit 1)" in result.message
        assert (path / "old.txt").is_file() and no_leftovers(tmp_path)

    def test_a_staging_clone_that_cannot_fast_forward_leaves_the_installation_alone(self, script, tmp_path):
        path = installed(tmp_path)
        script.fail["merge"] = 1
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "git merge --ff-only failed (exit 1) in a staging clone" in result.message
        assert (path / "old.txt").is_file() and no_leftovers(tmp_path)

    def test_a_candidate_whose_build_fails_leaves_the_installation_alone(self, script, tmp_path):
        path = installed(tmp_path)
        script.build = InstallResult(False, "build-test.sh exited with code 2", "the log")
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "was left completely untouched" in result.message and result.output == "the log"
        assert (path / "old.txt").is_file() and no_leftovers(tmp_path)

    def test_a_promotion_that_fails_is_returned_as_it_is(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        failed = InstallResult(False, "could not move the installed checkout aside")
        monkeypatch.setattr(install, "_promote", lambda *a, **k: failed)
        assert install.clone_or_pull(entry(), tmp_path) is failed

    def test_old_backups_that_were_deleted_are_counted_in_the_message(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        backup = tmp_path / "backup"
        monkeypatch.setattr(install, "_promote", lambda *a, **k: (backup,))
        monkeypatch.setattr(install, "prune_backups", lambda *a: [Path("one"), Path("two")])
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and "(2 older backup(s) deleted)" in result.message and str(backup) in result.message

    def test_an_environment_that_cannot_be_rebuilt_after_an_update_is_a_failure(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "_promote", lambda *a, **k: (None,))
        monkeypatch.setattr(install, "remove_generated_environments", lambda _path: True)
        monkeypatch.setattr(install, "_rebuild_environment", lambda *_a: InstallResult(False, "pip failed", ""))
        result = install.clone_or_pull(entry(), tmp_path)
        assert not result.ok and "pip failed" in result.message and result.output == "built"

    def test_a_release_layout_that_cannot_be_used_falls_back_to_the_older_layout(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        monkeypatch.setattr(install, "wants_releases", lambda *a: True)
        monkeypatch.setattr(install, "_update_as_release", lambda *a, **k: InstallResult(False, "no links here", code="layout_unavailable"))
        monkeypatch.setattr(install, "_promote", lambda *a, **k: (None,))
        result = install.clone_or_pull(entry(), tmp_path)
        assert result.ok and "Updated" in result.message

    def test_an_update_in_the_releases_layout_returns_what_that_layout_decided(self, script, monkeypatch, tmp_path):
        installed(tmp_path)
        decided = InstallResult(True, "Updated in its own release folder")
        monkeypatch.setattr(install, "wants_releases", lambda *a: True)
        monkeypatch.setattr(install, "_update_as_release", lambda *a, **k: decided)
        assert install.clone_or_pull(entry(), tmp_path) is decided


class TestAnUpdateAsARelease:
    @pytest.fixture
    def parts(self, script, monkeypatch, tmp_path):
        path = installed(tmp_path)
        script.manifests["FETCH_HEAD"] = SimpleNamespace(version="1.1.0", requires=())
        return SimpleNamespace(path=path, workspace=tmp_path)

    def update(self, parts, **kwargs):
        return install._update_as_release(entry(), parts.workspace, parts.path, SimpleNamespace(version="1.0.0"), SimpleNamespace(version="1.1.0"), SHA, "", None, **kwargs)

    def test_a_clone_that_fails_leaves_the_installation_alone(self, parts, script):
        script.fail["clone"] = 3
        result = self.update(parts)
        assert not result.ok and "could not create the release folder (exit 3)" in result.message
        assert (parts.path / "old.txt").is_file()
        assert not install.release_path(parts.workspace, "ARMOR-EXAMPLE", SHA).exists()

    def test_an_upstream_that_cannot_be_restored_leaves_the_installation_alone(self, parts, script):
        script.fail["remote"] = 3
        result = self.update(parts)
        assert not result.ok and "could not restore the real upstream remote on the new release (exit 3)" in result.message
        assert not install.release_path(parts.workspace, "ARMOR-EXAMPLE", SHA).exists()

    def test_a_fast_forward_that_fails_removes_the_release_folder(self, parts, script):
        script.fail["merge"] = 1
        result = self.update(parts)
        assert not result.ok and "git merge --ff-only failed (exit 1) in the new release" in result.message
        assert not install.release_path(parts.workspace, "ARMOR-EXAMPLE", SHA).exists()

    def test_a_build_that_fails_removes_the_release_folder_and_keeps_the_service(self, parts, script):
        script.build = InstallResult(False, "build-test.sh exited with code 1", "the log")
        result = self.update(parts)
        assert not result.ok and "was left completely untouched" in result.message
        assert not install.release_path(parts.workspace, "ARMOR-EXAMPLE", SHA).exists()

    def test_a_release_that_cannot_be_put_in_service_is_returned_as_it_is(self, parts, monkeypatch):
        failed = InstallResult(False, "could not put the new release in service (x)")
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: failed)
        assert self.update(parts) is failed

    def test_a_release_that_fails_its_check_is_returned_as_it_is(self, parts, monkeypatch):
        refusal = InstallResult(False, "the new release failed its check", code="rolled_back")
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: (None,))
        monkeypatch.setattr(install, "_check_after_switch", lambda *a, **k: refusal)
        assert self.update(parts) is refusal

    def test_older_releases_that_were_deleted_are_counted_and_a_migration_says_so(self, parts, monkeypatch):
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: (Path("previous"),))
        monkeypatch.setattr(install, "_check_after_switch", lambda *a, **k: None)
        monkeypatch.setattr(install, "prune_releases", lambda *a: [Path("one")])
        result = self.update(parts, migrating=True)
        assert result.ok and result.code == "layout_migrated" and "(1 older release(s) deleted)" in result.message
        assert result.params["version"] == "1.1.0" and "moved to the releases layout" in result.message

    def test_a_plain_update_in_the_layout_is_not_a_migration(self, parts, monkeypatch):
        monkeypatch.setattr(install, "_activate_release", lambda *a, **k: (None,))
        monkeypatch.setattr(install, "_check_after_switch", lambda *a, **k: None)
        monkeypatch.setattr(install, "prune_releases", lambda *a: [])
        result = self.update(parts)
        assert result.ok and result.code == "" and "older release(s)" not in result.message


class TestTheCheckAfterTheSwitch:
    def test_a_check_that_passes_says_nothing(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "verify_in_service", lambda *a: None)
        assert install._check_after_switch(entry(), tmp_path, tmp_path / "p", tmp_path / "r", SHA, None, None) is None

    def test_a_failed_check_that_is_undone_says_what_was_done(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "verify_in_service", lambda *a: "the manifest has no version")
        monkeypatch.setattr(install, "revert_to", lambda *a: "ARMOR-EXAMPLE is back on the release it was on (abc)")
        result = install._check_after_switch(entry(), tmp_path, tmp_path / "p", tmp_path / "r", SHA, None, None)
        assert result is not None and not result.ok and result.code == "rolled_back"
        assert "the manifest has no version" in result.message and "is back on the release it was on" in result.message

    def test_a_failed_check_that_cannot_be_undone_says_where_the_previous_installation_is(self, tmp_path, monkeypatch):
        def refuse(*_a):
            raise OSError("the link is in use")

        monkeypatch.setattr(install, "verify_in_service", lambda *a: "the manifest has no version")
        monkeypatch.setattr(install, "revert_to", refuse)
        previous = tmp_path / "previous"
        result = install._check_after_switch(entry(), tmp_path, tmp_path / "p", tmp_path / "r", SHA, previous, None)
        assert result is not None and result.code == "rollback_failed"
        assert "going back failed (the link is in use)" in result.message and str(previous) in result.message
        assert result.params["previous"] == str(previous)


class TestRestoringAndCleaningThePreviousCopies:
    def test_a_release_that_cannot_be_gone_back_to_is_reported_with_the_reason(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "in_service", lambda *a: tmp_path / "release")

        def nowhere(*_a):
            raise RuntimeError("ARMOR-EXAMPLE has no previous release to go back to")

        monkeypatch.setattr(install, "go_back", nowhere)
        result = install.restore_previous_copy(tmp_path, "ARMOR-EXAMPLE")
        assert not result.ok and result.code == "restore_failed" and "no previous release" in result.message

    def test_going_back_in_the_releases_layout_reports_the_switch(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "in_service", lambda *a: tmp_path / "release")
        monkeypatch.setattr(install, "go_back", lambda *a: "ARMOR-EXAMPLE: the release abc is back in service")
        result = install.restore_previous_copy(tmp_path, "ARMOR-EXAMPLE")
        assert result.ok and result.code == "restored" and "back in service" in result.message

    def test_a_rollback_that_fails_is_reported_and_never_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "in_service", lambda *a: None)
        monkeypatch.setattr(install, "list_backups", lambda *a: [tmp_path / "b"])

        def refuse(*_a):
            raise OSError("the checkout is in use")

        monkeypatch.setattr(install, "rollback", refuse)
        result = install.restore_previous_copy(tmp_path, "ARMOR-EXAMPLE")
        assert not result.ok and result.code == "restore_failed" and "the checkout is in use" in result.message

    def test_a_workspace_that_is_busy_is_reported_as_busy_when_restoring_and_when_cleaning(self, tmp_path, monkeypatch):
        class Busy:
            def __init__(self, _root):
                pass

            def __enter__(self):
                raise install.WorkspaceBusy("another updater is working on this workspace")

            def __exit__(self, *_a):
                return False

        monkeypatch.setattr(install, "WorkspaceLock", Busy)
        assert install.restore_previous_copy(tmp_path, "ARMOR-EXAMPLE").code == "busy"
        assert install.clean_previous_copies(tmp_path, "ARMOR-EXAMPLE").code == "busy"

    def test_an_unexpected_error_when_restoring_or_cleaning_becomes_a_failed_result(self, tmp_path, monkeypatch):
        def boom(*_a, **_k):
            raise ValueError("a disk that went away")

        monkeypatch.setattr(install, "recover_interrupted_promotions", boom)
        monkeypatch.setattr(install, "list_backups", boom)
        restored = install.restore_previous_copy(tmp_path, "ARMOR-EXAMPLE")
        cleaned = install.clean_previous_copies(tmp_path, "ARMOR-EXAMPLE")
        assert restored.code == "restore_failed" and "a disk that went away" in restored.message
        assert cleaned.code == "clean_failed" and "a disk that went away" in cleaned.message

    def test_the_summary_of_the_backups_of_a_workspace_without_any_is_zero(self, tmp_path):
        assert install.backup_summary(tmp_path) == (0, 0)
        assert install.backup_summary(tmp_path, "ARMOR-EXAMPLE") == (0, 0)


class TestTheBuildScript:
    def test_a_build_script_that_fails_reports_its_exit_code_and_its_output(self, tmp_path, monkeypatch):
        script_name = install.BUILD_TEST_SCRIPT_WINDOWS if install.os.name == "nt" else install.BUILD_TEST_SCRIPT_POSIX
        (tmp_path / script_name).write_text("exit 5", encoding="utf-8")
        monkeypatch.setattr(install, "_run", lambda cmd, cwd, capture_output=False: subprocess.CompletedProcess(cmd, 5, stdout="out", stderr="err"))
        result = install._run_build_script_at(tmp_path)
        assert not result.ok and "exited with code 5" in result.message and result.output == "out\nerr"

    def test_a_project_without_a_build_script_is_refused(self, tmp_path):
        result = install.run_build_script(entry(), tmp_path)
        assert not result.ok and "No non-versioning build-test" in result.message

    def test_the_updater_never_raises_whatever_goes_wrong_and_records_the_failure(self, tmp_path, monkeypatch):
        def boom(*_a, **_k):
            raise RuntimeError("a disk that went away")

        monkeypatch.setattr(install, "_install_or_update_locked", boom)
        recorded = []
        monkeypatch.setattr(install, "record_attempt", lambda *a, **k: recorded.append(k))
        results = install.install_or_update(entry(), tmp_path)
        assert len(results) == 1 and not results[0].ok and "RuntimeError: a disk that went away" in results[0].message
        assert recorded and recorded[0]["ok"] is False

    def test_a_failure_that_cannot_even_be_recorded_still_comes_back_as_a_result(self, tmp_path, monkeypatch):
        def boom(*_a, **_k):
            raise RuntimeError("first")

        def worse(*_a, **_k):
            raise OSError("second")

        monkeypatch.setattr(install, "_install_or_update_locked", boom)
        monkeypatch.setattr(install, "record_attempt", worse)
        results = install.install_or_update(entry(), tmp_path)
        assert [r.message for r in results] == ["RuntimeError: first"]

    def test_a_project_is_not_built_before_the_common_project_is_installed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "record_attempt", lambda *a, **k: None)
        results = install.install_or_update(entry(), tmp_path)
        assert not results[0].ok and "ARMOR-COMMON is not installed" in results[0].message

    def test_a_requirement_that_is_missing_stops_the_install_before_anything_else(self, tmp_path, monkeypatch):
        monkeypatch.setattr(install, "record_attempt", lambda *a, **k: None)
        needs = ProjectEntry("ARMOR-EXAMPLE", "python", "1.0.0", requires=("ARMOR-OTHER",))
        results = install.install_or_update(needs, tmp_path)
        assert results[0].code == "requires_missing"
