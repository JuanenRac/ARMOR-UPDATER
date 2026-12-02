# =============================================================================
# ARMOR-UPDATER - tests/test_releases_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The ways the releases layout can fail: a file system that cannot make links, a junction that cannot be made or removed, a switch cut in two, a checkout that cannot be backed up or
moved, a manifest or a commit that cannot be read after a switch, and the answers of `go_back` when there is nowhere to go. The Windows branches are tried on any system with a stand-in
for the `os` module, so nothing here depends on the machine the tests run on."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from armor_updater import releases


class NtOs:
    """The `os` module as Windows sees it: only `name` differs; renames and removals are recorded instead of made."""

    name = "nt"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def rmdir(self, path) -> None:
        self.calls.append(("rmdir", str(path), ""))

    def rename(self, source, target) -> None:
        self.calls.append(("rename", str(source), str(target)))

    def __getattr__(self, attribute):
        return getattr(os, attribute)


class RecordingJournal:
    def __init__(self) -> None:
        self.events: list[str] = []

    def begin(self, promotion) -> None:
        self.events.append("begin")

    def advance(self, phase: str) -> None:
        self.events.append(f"advance:{phase}")

    def complete(self) -> None:
        self.events.append("complete")


@pytest.fixture(autouse=True)
def _fresh_link_probe():
    releases._LINK_SUPPORT.clear()
    yield
    releases._LINK_SUPPORT.clear()


def _folder(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


class TestTheLinkProbe:
    def test_the_answer_is_tried_once_per_workspace_and_remembered(self, tmp_path, monkeypatch):
        first = releases.links_supported(tmp_path)

        def never(*_args, **_kwargs):
            raise AssertionError("the probe must not run twice")

        monkeypatch.setattr(releases, "make_link", never)
        assert releases.links_supported(tmp_path) is first

    def test_a_leftover_probe_of_an_earlier_run_does_not_fool_the_answer(self, tmp_path):
        probe = releases.state_directory(tmp_path) / ".link-probe"
        _folder(probe.with_name(".link-probe-target"))
        releases.make_link(probe, probe.with_name(".link-probe-target"))
        assert releases.links_supported(tmp_path) is True
        assert releases.link_target(probe) is None, "the probe is cleaned up"

    def test_a_probe_that_cannot_be_cleaned_up_still_gives_an_answer(self, tmp_path, monkeypatch):
        def locked(_link):
            raise OSError("in use")

        monkeypatch.setattr(releases, "_remove_link", locked)
        assert releases.links_supported(tmp_path) is True

    def test_a_workspace_that_cannot_make_links_says_no(self, tmp_path, monkeypatch):
        def refuse(_link, _target):
            raise OSError("no right to make a link")

        monkeypatch.setattr(releases, "make_link", refuse)
        assert releases.links_supported(tmp_path) is False


class TestReadingALink:
    def test_the_extended_length_prefix_of_a_junction_is_dropped(self, tmp_path, monkeypatch):
        wanted = tmp_path / "somewhere"
        monkeypatch.setattr(os, "readlink", lambda _path: "\\\\?\\" + str(wanted))
        assert releases.link_target(tmp_path / "link") == wanted

    def test_a_relative_link_is_read_from_the_folder_that_holds_it(self, tmp_path, monkeypatch):
        monkeypatch.setattr(os, "readlink", lambda _path: "sibling")
        assert releases.link_target(tmp_path / "link") == tmp_path / "sibling"

    def test_a_path_the_system_refuses_to_read_is_not_a_link(self, tmp_path, monkeypatch):
        def broken(_path):
            raise ValueError("embedded null byte")

        monkeypatch.setattr(os, "readlink", broken)
        assert releases.link_target(tmp_path / "link") is None


class TestWindowsBranches:
    def test_a_junction_that_windows_refuses_raises_what_it_said(self, tmp_path, monkeypatch):
        monkeypatch.setattr(releases, "os", NtOs())
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1, stdout="", stderr="Access is denied."))
        with pytest.raises(OSError, match="Access is denied"):
            releases.make_link(tmp_path / "link", tmp_path / "target")

    def test_a_junction_that_fails_without_a_word_still_raises_a_message(self, tmp_path, monkeypatch):
        monkeypatch.setattr(releases, "os", NtOs())
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], 1, stdout="", stderr=""))
        with pytest.raises(OSError, match="mklink /J failed"):
            releases.make_link(tmp_path / "link", tmp_path / "target")

    def test_removing_a_junction_removes_the_junction_and_never_what_it_points_at(self, tmp_path, monkeypatch):
        fake = NtOs()
        monkeypatch.setattr(releases, "os", fake)
        releases._remove_link(tmp_path / "link")
        assert fake.calls == [("rmdir", str(tmp_path / "link"), "")]

    def test_a_switch_on_windows_removes_the_old_junction_and_renames_the_new_one_into_its_place(self, tmp_path, monkeypatch):
        fake = NtOs()
        made: list[tuple[Path, Path]] = []
        monkeypatch.setattr(releases, "os", fake)
        monkeypatch.setattr(releases, "link_target", lambda _path: None)
        monkeypatch.setattr(releases, "make_link", lambda link, target: made.append((link, target)))
        link, target = tmp_path / "ARMOR-SERVER", tmp_path / "release"
        releases.switch_link(link, target)
        fresh = tmp_path / ".ARMOR-SERVER.link-new"
        assert made == [(fresh, target)]
        assert fake.calls == [("rmdir", str(link), ""), ("rename", str(fresh), str(link))]

    def test_a_new_link_left_beside_the_project_by_a_cut_switch_is_replaced(self, tmp_path, monkeypatch):
        removed: list[Path] = []
        monkeypatch.setattr(releases, "link_target", lambda path: path if path.name.endswith(".link-new") else None)
        monkeypatch.setattr(releases, "_remove_link", removed.append)
        monkeypatch.setattr(releases, "make_link", lambda link, target: None)
        monkeypatch.setattr(os, "replace", lambda a, b: None)
        monkeypatch.setattr(os, "rename", lambda a, b: None)
        releases.switch_link(tmp_path / "ARMOR-SERVER", tmp_path / "release")
        assert removed[0] == tmp_path / ".ARMOR-SERVER.link-new", "the stale new link goes first"


class TestHealingACutSwitch:
    def test_a_project_that_is_there_again_is_left_alone(self, tmp_path):
        target = _folder(tmp_path / "release")
        releases.make_link(tmp_path / ".ARMOR-SERVER.link-new", target)
        _folder(tmp_path / "ARMOR-SERVER")
        assert releases.heal_link(tmp_path) == []
        assert (tmp_path / "ARMOR-SERVER").is_dir()

    def test_a_rename_that_cannot_be_made_is_not_reported_as_done(self, tmp_path, monkeypatch):
        target = _folder(tmp_path / "release")
        releases.make_link(tmp_path / ".ARMOR-SERVER.link-new", target)

        def refuse(_source, _target):
            raise OSError("in use")

        monkeypatch.setattr(os, "rename", refuse)
        assert releases.heal_link(tmp_path) == []

    def test_a_plain_folder_with_the_name_of_a_new_link_is_not_taken_for_one(self, tmp_path):
        _folder(tmp_path / ".ARMOR-SERVER.link-new")
        assert releases.heal_link(tmp_path) == []


class TestWhichReleaseIsInService:
    def test_a_link_to_a_folder_outside_the_releases_is_not_a_release_in_service(self, tmp_path):
        outside = _folder(tmp_path / "somewhere-else")
        releases.make_link(tmp_path / "ARMOR-SERVER", outside)
        assert releases.in_service(tmp_path, "ARMOR-SERVER") is None

    def test_a_project_without_a_link_has_none_in_service(self, tmp_path):
        _folder(tmp_path / "ARMOR-SERVER")
        assert releases.in_service(tmp_path, "ARMOR-SERVER") is None


class TestPuttingAReleaseInService:
    def test_a_checkout_whose_history_cannot_be_saved_is_not_moved(self, tmp_path):
        checkout = _folder(tmp_path / "ARMOR-SERVER")
        (checkout / "keep.txt").write_text("mine", encoding="utf-8")
        new_release = _folder(tmp_path / "new")
        journal = RecordingJournal()
        # the checkout is not a git repository, so there is no history to put in a bundle
        with pytest.raises(OSError, match="backup of the history"):
            releases.activate(tmp_path, "ARMOR-SERVER", checkout, new_release, journal, "abc123")
        assert (checkout / "keep.txt").read_text(encoding="utf-8") == "mine"
        assert journal.events == [], "nothing was begun"

    def test_the_folder_a_checkout_is_moved_to_never_overwrites_an_earlier_one(self, tmp_path, monkeypatch):
        checkout = _folder(tmp_path / "ARMOR-SERVER")
        earlier = _folder(releases.release_path(tmp_path, "ARMOR-SERVER", "abc123"))
        new_release = _folder(tmp_path / "new")
        monkeypatch.setattr(releases, "backup_history", lambda *_a: tmp_path / "x.bundle")
        monkeypatch.setattr(releases, "make_link", lambda link, target: None)
        moved = releases.activate(tmp_path, "ARMOR-SERVER", checkout, new_release, RecordingJournal(), "abc123")
        assert moved is not None and moved.name == "abc123-2"
        assert earlier.is_dir() and moved.is_dir()

    def test_a_link_that_cannot_be_made_puts_the_checkout_back_and_closes_the_journal(self, tmp_path, monkeypatch):
        checkout = _folder(tmp_path / "ARMOR-SERVER")
        (checkout / "keep.txt").write_text("mine", encoding="utf-8")
        new_release = _folder(tmp_path / "new")
        journal = RecordingJournal()
        monkeypatch.setattr(releases, "backup_history", lambda *_a: tmp_path / "x.bundle")

        def refuse(_link, _target):
            raise OSError("no right to make a link")

        monkeypatch.setattr(releases, "make_link", refuse)
        with pytest.raises(OSError, match="no right"):
            releases.activate(tmp_path, "ARMOR-SERVER", checkout, new_release, journal, None)
        assert (checkout / "keep.txt").read_text(encoding="utf-8") == "mine", "the checkout is back where it was"
        assert journal.events == ["begin", "advance:backed_up", "complete"]


class TestTheCheckAfterTheSwitch:
    def _in_service(self, tmp_path: Path) -> tuple[Path, Path]:
        release = _folder(releases.release_path(tmp_path, "ARMOR-SERVER", "0123456789abcdef"))
        releases.make_link(tmp_path / "ARMOR-SERVER", release)
        return tmp_path / "ARMOR-SERVER", release

    def test_a_release_that_cannot_be_reached_is_reported_with_the_reason(self, tmp_path, monkeypatch):
        _link, release = self._in_service(tmp_path)

        class Unreachable:
            def resolve(self):
                raise OSError("the volume is gone")

        monkeypatch.setattr(releases, "link_target", lambda _path: Unreachable())
        message = releases.verify_in_service(tmp_path, "ARMOR-SERVER", release, "0123456789ab")
        assert message is not None and "cannot be reached" in message and "the volume is gone" in message

    def test_git_that_cannot_be_run_is_reported_and_does_not_crash(self, tmp_path, monkeypatch):
        _link, release = self._in_service(tmp_path)
        (release / releases._PROFILE.manifest_file).write_text('{"version": "1.0.0"}', encoding="utf-8")

        def missing(*_a, **_k):
            raise FileNotFoundError("git")

        monkeypatch.setattr(subprocess, "run", missing)
        assert releases.verify_in_service(tmp_path, "ARMOR-SERVER", release, "0123456789ab") == "the commit of the new release cannot be read"

    def test_a_manifest_that_is_not_json_is_reported_by_the_kind_of_error(self, tmp_path):
        _link, release = self._in_service(tmp_path)
        (release / releases._PROFILE.manifest_file).write_text("{broken", encoding="utf-8")
        message = releases.verify_in_service(tmp_path, "ARMOR-SERVER", release, "0123456789ab")
        assert message is not None and "cannot be read" in message and "JSONDecodeError" in message

    def test_a_manifest_that_is_a_list_has_no_version(self, tmp_path):
        _link, release = self._in_service(tmp_path)
        (release / releases._PROFILE.manifest_file).write_text("[1, 2]", encoding="utf-8")
        assert releases.verify_in_service(tmp_path, "ARMOR-SERVER", release, "0123456789ab") == "the manifest of the new release has no version"


class TestGoingBackAndReverting:
    def test_a_project_that_was_never_put_in_service_is_left_without_a_link_and_loses_the_failed_release(self, tmp_path):
        failed = _folder(releases.release_path(tmp_path, "ARMOR-SERVER", "0123456789abcdef"))
        message = releases.revert_to(tmp_path, "ARMOR-SERVER", None, failed)
        assert "was not put in service" in message
        assert not failed.exists()
        assert not (tmp_path / "ARMOR-SERVER").exists()

    def test_going_back_in_a_project_that_is_not_in_the_layout_says_so(self, tmp_path):
        _folder(tmp_path / "ARMOR-SERVER")
        with pytest.raises(RuntimeError, match="not in the releases layout"):
            releases.go_back(tmp_path, "ARMOR-SERVER")

    def test_going_back_with_one_release_only_says_there_is_nowhere_to_go(self, tmp_path):
        only = _folder(releases.release_path(tmp_path, "ARMOR-SERVER", "0123456789abcdef"))
        releases.make_link(tmp_path / "ARMOR-SERVER", only)
        with pytest.raises(RuntimeError, match="no previous release"):
            releases.go_back(tmp_path, "ARMOR-SERVER")
