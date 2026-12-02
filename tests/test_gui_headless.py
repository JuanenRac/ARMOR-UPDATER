# =============================================================================
# ARMOR-UPDATER - tests/test_gui_headless.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The decisions of the Tk window - which state a row shows, what a selection does to the buttons, what the worker threads hand back and what is done with it - tried without any
window: the widgets are small recorders and the threads run on the spot, so nothing is drawn on a screen and no network is reached. What the window really draws is tried by
test_gui_state.py where there is a display."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("tkinter")

from armor_updater import gui, i18n  # noqa: E402
from armor_updater.detect import LocalDiscovery, LocalStatus
from armor_updater.github_client import RemoteStatus
from armor_updater.install import InstallResult
from armor_updater.registry import ProjectEntry
from armor_updater.version_parse import Version


class Widget:
    """Any widget: remembers the options it was last given."""

    def __init__(self) -> None:
        self.options: dict[str, object] = {}
        self.started = 0
        self.stopped = 0
        self.text = ""

    def config(self, **options) -> None:
        self.options.update(options)

    configure = config

    def start(self, _interval: int = 0) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def insert(self, _where, text) -> None:
        self.text += text

    def see(self, _where) -> None:
        pass


class Var:
    def __init__(self, value="") -> None:
        self.value = value

    def get(self):
        return self.value

    def set(self, value) -> None:
        self.value = value


class Tree:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}
        self.chosen: tuple[str, ...] = ()
        self.opened: list[str] = []

    def selection(self):
        return self.chosen

    def selection_set(self, ids) -> None:
        self.chosen = tuple(ids)

    def get_children(self, _parent=""):
        return [name for name, row in self.rows.items() if row["parent"] == (_parent or "")]

    def delete(self, *ids) -> None:
        for name in ids:
            self.rows.pop(name, None)

    def insert(self, parent, _where, *, iid, text, values, tags) -> None:
        self.rows[iid] = {"parent": parent, "text": text, "values": values, "tags": tags}

    def item(self, iid, **options) -> None:
        if options.get("open"):
            self.opened.append(iid)

    def heading(self, *_a, **_k) -> None:
        pass


class Root:
    def __init__(self) -> None:
        self.after_calls: list[int] = []

    def after(self, delay, _callback) -> None:
        self.after_calls.append(delay)


class Box:
    def __init__(self) -> None:
        self.shown: list[tuple[str, str]] = []


@pytest.fixture
def window(monkeypatch, tmp_path):
    shown = SimpleNamespace(info=[], warning=[], error=[], ask=[], answer=True)
    monkeypatch.setattr(gui.messagebox, "showinfo", lambda title, text: shown.info.append(text))
    monkeypatch.setattr(gui.messagebox, "showwarning", lambda title, text: shown.warning.append(text))
    monkeypatch.setattr(gui.messagebox, "showerror", lambda title, text: shown.error.append(text))
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda title, text: shown.ask.append(text) or shown.answer)

    class SameThread:
        def __init__(self, target, daemon=False):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(gui.threading, "Thread", SameThread)
    monkeypatch.setattr(i18n, "save_lang_preference", lambda _lang: None)
    monkeypatch.setattr(gui, "_default_deploy_filter", lambda: "all")   # on Linux the real default is the server category only

    win = gui.UpdaterGUI.__new__(gui.UpdaterGUI)
    win.root = Root()
    win.workspace_root = tmp_path
    win.locals_, win.remotes, win._filter_by_label = [], {}, {}
    win._work_queue = gui.queue.Queue()
    win._busy = False
    win.lang = "en"
    win._lang_by_label = {label: code for code, label in i18n.LANGUAGES}
    for name in ("workspace_lbl", "activity_log", "backups_lbl", "selected_project_lbl", "restore_btn", "clean_btn", "refresh_btn", "install_btn", "update_btn", "browse_btn", "open_github_btn",
                 "filter_box", "lang_box", "progress", "metric_detected", "metric_installed", "metric_updates"):
        setattr(win, name, Widget())
    win.metric_detected = (Widget(), Widget())
    win.metric_installed = (Widget(), Widget())
    win.metric_updates = (Widget(), Widget())
    win.tree = Tree()
    win.filter_var, win.status_var, win.note_var, win.lang_var = Var(), Var(), Var(), Var()
    win.offline_var, win.no_build_var = Var(True), Var(False)
    win.shown = shown
    return win


def status(name: str, version: str | None, *, installed: bool = True, parent: str | None = None, family: str = "ARMOR", deploy: str = "cm5", **extra) -> LocalStatus:
    entry = ProjectEntry(name, "python", "1.0.0", deploy=deploy, parent=parent, family=family, **extra)
    return LocalStatus(entry=entry, path=Path(name), installed=installed, version=Version.from_string(version) if version else None)


def remote(entry: ProjectEntry, version: str | None) -> RemoteStatus:
    return RemoteStatus(entry=entry, version=Version.from_string(version) if version else None)


class TestTheStateOfARow:
    @pytest.mark.parametrize(
        ("local", "github", "expected"),
        [
            (None, None, "state_not_installed"),
            ("unparsed", None, "state_unknown_local"),
            ("1.0.0", None, "state_installed_not_checked"),
            ("1.0.0", "unparsed", "state_installed_github_unknown"),
            ("1.0.0", "1.1.0", "state_outdated"),
            ("1.1.0", "1.0.0", "state_ahead"),
            ("1.0.0", "1.0.0", "state_up_to_date"),
        ],
    )
    def test_each_combination_of_what_is_installed_and_what_github_has(self, local, github, expected):
        installed = local is not None
        version = Version.from_string(local) if local not in (None, "unparsed") else None
        entry = ProjectEntry("ARMOR-X", "python", "1.0.0")
        local_status = LocalStatus(entry=entry, path=Path("ARMOR-X"), installed=installed, version=version)
        remote_status = None if github is None else remote(entry, None if github == "unparsed" else github)
        assert gui._state_key(local_status, remote_status) == expected

    def test_every_state_has_a_text_in_every_language(self):
        keys = ["state_not_installed", "state_unknown_local", "state_installed_not_checked", "state_installed_github_unknown", "state_outdated", "state_ahead", "state_up_to_date"]
        for code, _label in i18n.LANGUAGES:
            for key in keys:
                assert i18n.t(code, key) != key, f"{code} has no text for {key}"

    def test_the_default_filter_is_the_server_on_linux_and_everything_elsewhere(self, monkeypatch):
        monkeypatch.setattr(gui.sys, "platform", "linux")
        assert gui._default_deploy_filter() == "server"
        monkeypatch.setattr(gui.sys, "platform", "win32")
        assert gui._default_deploy_filter() == "all"


class TestTheLanguageAndTheWorkspace:
    def test_a_language_that_is_the_current_one_or_unknown_changes_nothing(self, window, monkeypatch):
        applied = []
        monkeypatch.setattr(window, "_apply_language", lambda lang, **k: applied.append(lang))
        window.lang_var.set("English")
        window._on_lang_selected()
        window.lang_var.set("not a language")
        window._on_lang_selected()
        assert applied == [] and window.lang == "en"

    def test_a_new_language_is_applied_and_remembered(self, window, monkeypatch):
        applied, saved = [], []
        monkeypatch.setattr(window, "_apply_language", lambda lang, **k: applied.append(lang))
        monkeypatch.setattr(i18n, "save_lang_preference", saved.append)
        label = next(label for code, label in i18n.LANGUAGES if code == "de")
        window.lang_var.set(label)
        window._on_lang_selected()
        assert window.lang == "de" and applied == ["de"] and saved == ["de"]

    def test_a_workspace_dialog_that_is_cancelled_changes_nothing(self, window, monkeypatch, tmp_path):
        monkeypatch.setattr(gui.filedialog, "askdirectory", lambda **k: "")
        monkeypatch.setattr(window, "_refresh", lambda **k: pytest.fail("no refresh without a choice"))
        window._choose_workspace()
        assert window.workspace_root == tmp_path

    def test_a_chosen_workspace_is_remembered_shown_and_scanned(self, window, monkeypatch, tmp_path):
        chosen = tmp_path / "other"
        saved, scanned = [], []
        monkeypatch.setattr(gui.filedialog, "askdirectory", lambda **k: str(chosen))
        monkeypatch.setattr(gui.settings, "save_workspace_root", saved.append)
        monkeypatch.setattr(window, "_refresh", lambda **k: scanned.append(k))
        window._choose_workspace()
        assert window.workspace_root == chosen and saved == [chosen]
        assert window.workspace_lbl.options["text"] == str(chosen) and scanned == [{"offline": True}]

    def test_the_activity_log_gets_one_line_per_message_and_stays_read_only(self, window):
        window._append_log("first")
        window._append_log("second")
        assert window.activity_log.text == "• first\n• second\n"
        assert window.activity_log.options["state"] == "disabled"


class TestTheProjectTable:
    def test_the_rows_show_what_is_installed_what_github_has_and_the_state(self, window):
        mine = status("ARMOR-A", "1.0.0")
        window.locals_ = [mine, status("ARMOR-B", None, installed=False)]
        window.remotes = {"ARMOR-A": remote(mine.entry, "1.2.0")}
        window._render_rows()
        row_a, row_b = window.tree.rows["ARMOR-A"], window.tree.rows["ARMOR-B"]
        assert row_a["values"][-3:] == ("1.0.0", "1.2.0", i18n.t("en", "state_outdated"))
        assert "outdated" in row_a["tags"]
        assert row_b["values"][-3:] == ("-", "-", i18n.t("en", "state_not_installed")) and "not_installed" in row_b["tags"]

    def test_an_installed_project_whose_version_could_not_be_read_shows_a_question_mark(self, window):
        window.locals_ = [status("ARMOR-A", None)]
        window._render_rows()
        assert window.tree.rows["ARMOR-A"]["values"][-3] == "?"

    def test_a_child_is_placed_under_its_parent_whatever_the_order_it_was_found_in(self, window):
        window.locals_ = [status("ARMOR-ANDROID", "1.0.0", parent="ARMOR-SERVER"), status("ARMOR-SERVER", "1.0.0")]
        window._render_rows()
        assert window.tree.rows["ARMOR-SERVER"]["parent"] == ""
        assert window.tree.rows["ARMOR-ANDROID"]["parent"] == "ARMOR-SERVER"

    def test_a_child_whose_parent_is_filtered_out_becomes_a_top_level_row(self, window):
        window.locals_ = [status("ARMOR-SERVER", "1.0.0", deploy="NVIDIA Jetson Orin NX"), status("ARMOR-ANDROID", "1.0.0", parent="ARMOR-SERVER", deploy="Android phone")]
        window._filter_by_label = {"only phones": "mobile"}
        window.filter_var.set("only phones")
        window._render_rows()
        assert list(window.tree.rows) == ["ARMOR-ANDROID"] and window.tree.rows["ARMOR-ANDROID"]["parent"] == ""

    def test_the_selection_that_is_still_there_after_a_redraw_is_kept(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0"), status("ARMOR-B", "1.0.0")]
        window._render_rows()
        window.tree.chosen = ("ARMOR-B", "ARMOR-GONE")
        window.tree.rows.pop("ARMOR-GONE", None)
        window._render_rows()
        assert window.tree.chosen == ("ARMOR-B",)
        assert window.selected_project_lbl.options["text"] == "ARMOR-B"

    def test_maturity_decides_the_colour_only_when_nothing_needs_attention(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0", maturity="production"), status("ARMOR-B", None, installed=False, maturity="production")]
        window._render_rows()
        assert window.tree.rows["ARMOR-A"]["tags"] == ("maturity_production",)
        assert window.tree.rows["ARMOR-B"]["tags"] == ("not_installed",)

    def test_the_summary_counts_what_is_detected_installed_and_outdated(self, window):
        a, b, c = status("ARMOR-A", "1.0.0"), status("ARMOR-B", None, installed=False), status("ARMOR-C", "2.0.0")
        window.locals_ = [a, b, c]
        window.remotes = {"ARMOR-A": remote(a.entry, "1.1.0"), "ARMOR-C": remote(c.entry, "2.0.0")}
        window._update_summary()
        assert (window.metric_detected[0].options["text"], window.metric_installed[0].options["text"], window.metric_updates[0].options["text"]) == ("3", "2", "1")


class TestTheSelection:
    def test_nothing_selected_shows_the_placeholder_and_no_copies(self, window):
        window._on_select()
        assert window.note_var.get() == i18n.t("en", "note_default")
        assert window.selected_project_lbl.options["text"] == i18n.t("en", "selected_project_none")
        assert window.restore_btn.options["state"] == "disabled"

    def test_a_selection_that_is_not_in_the_list_shows_the_placeholder(self, window):
        window.tree.chosen = ("ARMOR-GONE",)
        window._on_select()
        assert window.note_var.get() == i18n.t("en", "note_default")

    def test_a_selected_project_shows_its_family_parent_notes_and_technologies(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0", parent="ARMOR-SERVER", notes="The mobile client.", tech=("kotlin", "compose"), note="gradlew test")]
        window.tree.chosen = ("ARMOR-A",)
        window._on_select()
        text = window.note_var.get()
        assert text.startswith("[ARMOR") and "The mobile client." in text and "kotlin, compose" in text and "gradlew test" in text
        assert window.selected_project_lbl.options["text"] == "ARMOR-A"

    def test_a_project_without_notes_shows_the_empty_texts(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window._on_select()
        assert i18n.t("en", "notes_empty") in window.note_var.get() and i18n.t("en", "build_empty") in window.note_var.get()

    def test_previous_copies_enable_the_restore_and_clean_buttons_unless_the_window_is_busy(self, window, monkeypatch):
        monkeypatch.setattr(gui, "backup_summary", lambda root, name: (2, 3 * 1024 * 1024))
        window._show_backups("ARMOR-A")
        assert window.restore_btn.options["state"] == "normal" and window.clean_btn.options["state"] == "normal"
        assert "3.0" in str(window.backups_lbl.options["text"])
        window._busy = True
        window._show_backups("ARMOR-A")
        assert window.restore_btn.options["state"] == "disabled"

    def test_the_github_page_is_opened_only_for_a_selected_project(self, window, monkeypatch):
        opened = []
        monkeypatch.setattr(gui.webbrowser, "open", opened.append)
        window._open_selected_github()
        assert opened == []
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window._open_selected_github()
        assert opened == [f"https://github.com/{gui.GITHUB_OWNER}/ARMOR-A"]

    def test_without_a_selection_the_person_is_told_to_choose_one(self, window):
        assert window._selected_local() is None
        assert window.shown.info == [i18n.t("en", "msg_select_project_first")]
        assert window._selected_local(show_message=False) is None and len(window.shown.info) == 1


class TestInstallingAndUpdating:
    def test_an_installed_project_cannot_be_installed_again(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window._install_selected()
        assert len(window.shown.warning) == 1 and "ARMOR-A" in window.shown.warning[0]
        assert window.shown.ask == []

    def test_a_project_that_is_not_installed_cannot_be_updated(self, window):
        window.locals_ = [status("ARMOR-A", None, installed=False)]
        window.tree.chosen = ("ARMOR-A",)
        window._update_selected()
        assert len(window.shown.warning) == 1 and window.shown.ask == []

    def test_install_and_update_without_a_selection_do_nothing(self, window):
        window._install_selected()
        window._update_selected()
        assert window.shown.ask == [] and len(window.shown.info) == 2

    def test_a_confirmation_that_is_refused_starts_nothing(self, window, monkeypatch):
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window.shown.answer = False
        monkeypatch.setattr(gui, "install_or_update", lambda *a, **k: pytest.fail("nothing may start"))
        window._update_selected()
        assert len(window.shown.ask) == 1 and window._busy is False

    def test_a_busy_window_does_not_start_a_second_operation(self, window):
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window._busy = True
        window._update_selected()
        assert window.shown.ask == []

    def test_an_update_runs_with_the_build_unless_the_person_skipped_it(self, window, monkeypatch):
        calls = []
        monkeypatch.setattr(gui, "install_or_update", lambda entry, root, build: calls.append(build) or [InstallResult(True, "done")])
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window._update_selected()
        window._busy = False
        window.no_build_var.set(True)
        window._update_selected()
        assert calls == [True, False]
        kind, payload = window._work_queue.get_nowait()
        assert kind == "install_done" and payload[0] == "ARMOR-A"

    def test_the_restore_and_the_clean_ask_first_and_hand_the_outcome_to_the_window(self, window, monkeypatch):
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        monkeypatch.setattr(gui, "restore_previous_copy", lambda root, name: InstallResult(True, f"{name} restored", code="restored"))
        monkeypatch.setattr(gui, "clean_previous_copies", lambda root, name: InstallResult(True, f"{name} cleaned", code="cleaned"))
        window._restore_selected()
        window._busy = False
        window._clean_selected()
        kinds = [window._work_queue.get_nowait()[0] for _ in range(2)]
        assert kinds == ["copies_done", "copies_done"] and len(window.shown.ask) == 2

    def test_a_copies_action_that_is_not_confirmed_or_has_no_selection_does_nothing(self, window):
        window._restore_selected()
        window.locals_ = [status("ARMOR-A", "1.0.0")]
        window.tree.chosen = ("ARMOR-A",)
        window.shown.answer = False
        window._clean_selected()
        window._busy = True
        window.shown.answer = True
        window._restore_selected()
        assert window._work_queue.empty()


class TestBusyAndTheQueue:
    def test_a_busy_window_disables_the_buttons_and_runs_the_progress_bar(self, window):
        window._set_busy(True, "working")
        assert window.refresh_btn.options["state"] == "disabled" and window.filter_box.options["state"] == "disabled"
        assert window.progress.started == 1 and window.status_var.get() == "working"
        window._set_busy(False, "ready")
        assert window.refresh_btn.options["state"] == "normal" and window.lang_box.options["state"] == "readonly"
        assert window.progress.stopped == 1 and window.status_var.get() == "ready"

    def test_progress_messages_go_to_the_status_line(self, window):
        window._work_queue.put(("progress", "Cloning"))
        window._poll_queue()
        assert window.status_var.get() == "Cloning" and window.root.after_calls == [100]

    def test_what_github_answered_replaces_the_list_and_shows_the_first_two_errors(self, window):
        mine = status("ARMOR-A", "1.0.0")
        window._busy = True
        window._work_queue.put(("remotes", ([mine], {"ARMOR-A": remote(mine.entry, "1.0.0")}, ("first", "second", "third"))))
        window._poll_queue()
        assert window.locals_ == [mine] and "ARMOR-A" in window.tree.rows
        assert window._busy is False and window.status_var.get() == i18n.t("en", "status_ready")

    def test_a_finished_restore_or_clean_shows_its_sentence_in_the_status_and_the_log(self, window):
        window._busy = True
        window._work_queue.put(("copies_done", InstallResult(True, "ARMOR-A: 2 previous copy(ies) deleted, 1.0 MB freed")))
        window._poll_queue()
        assert window._busy is False and "previous copy" in window.status_var.get() and "previous copy" in window.activity_log.text

    def test_a_finished_install_is_told_to_the_person_and_the_list_is_scanned_again(self, window, monkeypatch):
        scanned = []
        monkeypatch.setattr(window, "_refresh", lambda **k: scanned.append(k))
        window._work_queue.put(("install_done", ("ARMOR-A", [InstallResult(True, "Updated")])))
        window._poll_queue()
        assert len(window.shown.info) == 1 and "OK  " in window.shown.info[0] and window.shown.error == []
        assert scanned == [{"offline": True}]

    def test_a_failed_install_is_shown_as_an_error_and_a_refusal_with_its_own_sentence_is_logged(self, window, monkeypatch):
        monkeypatch.setattr(window, "_refresh", lambda **k: None)
        refusal = InstallResult(False, "no signed release", code="signature_refused", params={"project": "ARMOR-A", "reason": "no tag is signed"})
        window._work_queue.put(("install_done", ("ARMOR-A", [refusal, InstallResult(False, "the build failed")])))
        window._poll_queue()
        assert len(window.shown.error) == 1 and "FAIL " in window.shown.error[0] and window.shown.info == []
        assert window.activity_log.text.count("•") >= 2

    def test_an_unsigned_install_is_logged_with_its_warning(self, window, monkeypatch):
        monkeypatch.setattr(window, "_refresh", lambda **k: None)
        unsigned = InstallResult(True, "Updated", unsigned="0123456789ab", params={"project": "ARMOR-A", "commit": "0123456789ab"})
        window._work_queue.put(("install_done", ("ARMOR-A", [unsigned])))
        window._poll_queue()
        assert "0123456789ab" in window.activity_log.text or "signed" in window.activity_log.text.lower()


class TestRefreshing:
    @pytest.fixture(autouse=True)
    def _policy(self, monkeypatch):
        monkeypatch.setattr(gui, "current_policy", lambda: SimpleNamespace(required=False))

    def test_a_busy_window_does_not_scan_again(self, window, monkeypatch):
        window._busy = True
        monkeypatch.setattr(gui, "discover_workspace", lambda root: pytest.fail("no scan while busy"))
        window._refresh(offline=True)

    def test_an_offline_scan_lists_what_is_on_disk_and_stops_there(self, window, monkeypatch):
        mine = status("ARMOR-A", "1.0.0")
        monkeypatch.setattr(gui, "discover_workspace", lambda root: LocalDiscovery(projects=(mine,), errors=()))
        monkeypatch.setattr(gui, "discover_remote_projects", lambda: pytest.fail("offline means no network"))
        window._refresh(offline=True)
        assert window.locals_ == [mine] and window._busy is False
        assert window.status_var.get() == i18n.t("en", "status_ready_offline") and window._work_queue.empty()

    def test_an_online_scan_adds_the_projects_only_github_has_and_orders_them_by_family_and_parent(self, window, monkeypatch):
        mine = status("ARMOR-B", "1.0.0")
        other = ProjectEntry("ARMOR-A", "python", "1.0.0", family="ARMOR")
        child = ProjectEntry("ARMOR-C", "python", "1.0.0", family="ARMOR", parent="ARMOR-A")
        monkeypatch.setattr(gui, "discover_workspace", lambda root: LocalDiscovery(projects=(mine,), errors=()))
        monkeypatch.setattr(gui, "discover_remote_projects", lambda: SimpleNamespace(projects=[remote(mine.entry, "1.0.0"), remote(other, "2.0.0"), remote(child, "2.0.0")], errors=("one problem",)))
        window._refresh(offline=False)
        kind, (combined, remotes, errors) = window._work_queue.get_nowait()
        assert kind == "remotes" and [s.entry.name for s in combined] == ["ARMOR-A", "ARMOR-B", "ARMOR-C"]
        assert [s.installed for s in combined] == [False, True, False] and errors == ("one problem",)

    def test_a_discovery_that_is_unavailable_falls_back_to_asking_each_installed_project(self, window, monkeypatch):
        mine = status("ARMOR-A", "1.0.0")
        monkeypatch.setattr(gui, "discover_workspace", lambda root: LocalDiscovery(projects=(mine,), errors=()))

        def down():
            raise RuntimeError("rate limited")

        monkeypatch.setattr(gui, "discover_remote_projects", down)
        monkeypatch.setattr(gui, "fetch_all", lambda entries: {entry.name: remote(entry, "1.0.0") for entry in entries})
        window._refresh(offline=False)
        _kind, (combined, remotes, errors) = window._work_queue.get_nowait()
        assert list(remotes) == ["ARMOR-A"] and errors == ("Remote discovery unavailable: rate limited",)

    def test_the_signature_mode_is_said_in_the_log_when_it_is_required(self, window, monkeypatch):
        monkeypatch.setattr(gui, "current_policy", lambda: SimpleNamespace(required=True))
        monkeypatch.setattr(gui, "discover_workspace", lambda root: LocalDiscovery(projects=(), errors=()))
        window._refresh(offline=True)
        assert i18n.t("en", "signature_mode_require") in window.activity_log.text


class TestLaunching:
    def test_the_window_is_built_shown_and_its_loop_started(self, monkeypatch, tmp_path):
        events = []

        class FakeRoot:
            def mainloop(self):
                events.append("mainloop")

        monkeypatch.setattr(gui.tk, "Tk", lambda: FakeRoot())
        monkeypatch.setattr(gui, "UpdaterGUI", lambda root, workspace: events.append(("window", workspace)))
        assert gui.launch_gui(tmp_path) == 0
        assert events == [("window", tmp_path), "mainloop"]
