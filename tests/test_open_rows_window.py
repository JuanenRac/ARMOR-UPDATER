# =============================================================================
# ARMOR-UPDATER - tests/test_open_rows_window.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The windows: the filter the list starts with, a busy window (folder and closing), the settings of the window, and what happens when the Qt Quick window cannot be loaded."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from armor_updater import github_client, main, settings
from armor_updater.github_client import RemoteStatus
from armor_updater.registry import ProjectEntry
from armor_updater.version_parse import Version

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_the_release_channel_compares_with_the_newest_release_also_in_status(monkeypatch):
    monkeypatch.setenv("ARMOR_UPDATER_CHANNEL", "release")
    monkeypatch.setattr(github_client, "_fetch_one", lambda entry, token: RemoteStatus(entry=entry, version=Version(2, 0, 0)))
    monkeypatch.setattr(github_client, "_newest_release", lambda owner, name: ("1.5.0", "a" * 40))
    result = github_client.fetch_all([ProjectEntry("ARMOR-EXAMPLE", "python")], token="t")["ARMOR-EXAMPLE"]
    assert result.version == Version(1, 5, 0) and result.commit == "a" * 40


def test_a_window_that_does_not_load_falls_back_to_the_other_one(monkeypatch, tmp_path, capsys):
    gui = pytest.importorskip("armor_updater.gui")
    qt_gui = pytest.importorskip("armor_updater.qt_gui")
    opened = []
    monkeypatch.setattr(main, "resolve_workspace_root", lambda: tmp_path)
    monkeypatch.setattr(qt_gui, "launch_qt_gui", lambda root: main.QML_NOT_LOADED)
    monkeypatch.setattr(gui, "launch_gui", lambda root: opened.append(root) or 0)
    monkeypatch.setattr(main.sys, "argv", ["armor-updater"])
    assert main.main() == 0 and opened == [tmp_path]


def test_the_tk_window_asks_before_closing_while_it_works(monkeypatch):
    gui = pytest.importorskip("armor_updater.gui")
    window_class = next(value for value in vars(gui).values() if isinstance(value, type) and "_on_close" in vars(value))
    closed, answers = [], [False, True]
    window = SimpleNamespace(_busy=True, t=lambda key, **_: key, root=SimpleNamespace(destroy=lambda: closed.append(True)))
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *_a: answers.pop(0))
    window_class._on_close(window)
    assert not closed
    window_class._on_close(window)
    assert closed


@pytest.fixture()
def world(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from test_qt_bridge import world as make
    return make.__wrapped__(tmp_path, monkeypatch)


@pytest.fixture()
def bridge(world):
    return world.bridge


def test_the_list_of_the_qt_window_starts_showing_everything(tmp_path, monkeypatch, world):
    from armor_updater import qt_gui
    fresh = qt_gui.UpdaterBridge(tmp_path, tmp_path / "other.log")
    assert fresh.deployFilter == "all"
    fresh.setDeploy("server")
    assert fresh.deployFilter == "server"


def test_the_folder_cannot_change_while_the_qt_window_works(bridge, tmp_path):
    before = bridge._workspace_root
    bridge._busy = True
    bridge.setWorkspaceUrl(str(tmp_path / "elsewhere"))
    assert bridge._workspace_root == before


def test_the_settings_of_the_qt_window_are_saved_and_only_known_values_are_taken(bridge, monkeypatch):
    monkeypatch.delenv("ARMOR_UPDATER_CHANNEL", raising=False)
    monkeypatch.delenv("ARMOR_UPDATER_LAYOUT", raising=False)
    monkeypatch.delenv("ARMOR_UPDATER_REQUIRE_SIGNED", raising=False)
    for key, value in (("update_channel", "development"), ("deploy_layout", "checkout"), ("signature_policy", "require"), ("service_check", "false")):
        bridge.setOption(key, value)
    bridge.setOption("update_channel", "nonsense")
    bridge.setOption("anything", "x")
    assert (bridge.updateChannel, bridge.deployLayout, bridge.signaturePolicy, bridge.serviceCheck) == ("development", "checkout", "require", False)
    assert "anything" not in settings.load_settings() and bridge.settingsOverridden == ""
    monkeypatch.setenv("ARMOR_UPDATER_CHANNEL", "release")
    assert "ARMOR_UPDATER_CHANNEL" in bridge.settingsOverridden


def test_the_tk_window_keeps_its_folder_while_it_works(monkeypatch):
    gui = pytest.importorskip("armor_updater.gui")
    window_class = next(value for value in vars(gui).values() if isinstance(value, type) and "_choose_workspace" in vars(value))
    said = []
    window = SimpleNamespace(_busy=True, t=lambda key, **_: key)
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda *args: said.append(args))
    monkeypatch.setattr(gui.filedialog, "askdirectory", lambda **_: pytest.fail("no folder is asked for"))
    window_class._choose_workspace(window)
    assert said
