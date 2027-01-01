# =============================================================================
# ARMOR-UPDATER - Optional "releases + current link" layout: releases.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""How an installed project is laid out. The default is the `releases` layout; `"deploy_layout": "checkout"` in `~/.armor_updater_settings.json` (or `ARMOR_UPDATER_LAYOUT=checkout`) keeps
the older one.

The older layout (`"checkout"`): `<workspace>/<project>` is the checkout, a candidate is built in a staging folder and moved into place with two renames. Its weak point is that a
build that bakes absolute paths (a virtual environment, an editable install) was made in the staging folder and has to be made again in the final place.

In the `releases` layout `<workspace>/<project>` is a LINK (a symbolic link, or a junction on Windows) to a folder
`<workspace>/.armor-updater/releases/<project>/<commit>/`. A candidate is cloned and built directly in its final folder, so nothing has to be rebuilt afterwards, and it is put in
service by switching the link: the previous release stays on disk untouched, so going back is one more switch of the link (`rollback`).

Safeguards:
* a project that is a real checkout is migrated by its own next update (journalled; a backup of its history is written first, and the checkout is kept as a release); the person can
  keep the old layout by choosing `checkout`, and where links cannot be made at all the updater falls back to it by itself;
* a failed clone or build deletes only its own new release folder and never touches the link or the release in service;
* the first switch of a project that is a real checkout moves that checkout to `releases/<project>/<commit>/` (journalled, undone by the next run after a crash) and, if the link
  cannot be made, moves it back;
* ARMOR-UPDATER migrates itself like any other project; where the running program cannot be moved from under its own feet (Windows locks the folder) the move is undone and the
  checkout flow is used, with no loss;
* only the newest few releases are kept, and never the one in service.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from .console_flags import NO_WINDOW
from .promotion import Promotion, keep_mark, plain_project_name, state_directory
from .settings import load_settings
from .staging import _rmtree_best_effort
from .updater_core import PROFILE as _PROFILE

LAYOUT_CHECKOUT = "checkout"
LAYOUT_RELEASES = "releases"
RELEASES_DIRECTORY = "releases"
#: How many releases of a project are kept (the one in service included).
DEFAULT_KEEP_RELEASES = 3
SELF_PROJECT = "ARMOR-UPDATER"
BACKUPS_OF_LAYOUT = "layout-backups"


def chosen_layout() -> str | None:
    """What the person asked for (`checkout` or `releases`), or None when they said nothing valid. The environment wins over the saved settings."""
    chosen = _PROFILE.env_text("LAYOUT").strip().lower() or str(load_settings().get("deploy_layout", "")).strip().lower()
    return chosen if chosen in (LAYOUT_CHECKOUT, LAYOUT_RELEASES) else None


def current_layout() -> str:
    """`releases` (the default) or `checkout` when the person chose it. Anything unknown means the default."""
    return LAYOUT_CHECKOUT if chosen_layout() == LAYOUT_CHECKOUT else LAYOUT_RELEASES


_LINK_SUPPORT: dict[str, bool] = {}


def links_supported(workspace_root: Path) -> bool:
    """Whether a link to a folder can be made in the updater's state folder (a file system without links, or a user without the right, cannot). Tried once per workspace."""
    key = str(workspace_root)
    if key not in _LINK_SUPPORT:
        probe = state_directory(workspace_root) / ".link-probe"
        target = probe.with_name(".link-probe-target")
        ok = False
        try:
            target.mkdir(parents=True, exist_ok=True)
            if link_target(probe) is not None:
                _remove_link(probe)
            make_link(probe, target)
            ok = link_target(probe) is not None
        except OSError:
            ok = False
        finally:
            try:
                if link_target(probe) is not None:
                    _remove_link(probe)
                target.rmdir()
            except OSError:
                pass
        _LINK_SUPPORT[key] = ok
    return _LINK_SUPPORT[key]


def wants_releases(project: str, workspace_root: Path | None = None) -> bool:
    """Whether `project` is installed in the releases layout. When the person did not choose and the workspace cannot hold links, the answer is no (the old layout works everywhere)."""
    if current_layout() != LAYOUT_RELEASES:
        return False
    if chosen_layout() is None and workspace_root is not None and not links_supported(workspace_root):
        return False
    return True


def backup_history(workspace_root: Path, project: str, path: Path) -> Path | None:
    """Writes a git bundle with the whole history of the checkout at `path` before it is moved into the releases layout. Returns the file, or None when it could not be made (the
    migration is then not attempted)."""
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=60).stdout.strip() or "unknown"
    directory = state_directory(workspace_root) / BACKUPS_OF_LAYOUT / project
    target = directory / f"{commit[:12]}.bundle"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["git", "bundle", "create", str(target), "--all"], cwd=path, capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    return target if done.returncode == 0 and target.is_file() else None


def releases_directory(workspace_root: Path, project: str) -> Path:
    plain_project_name(project)
    return state_directory(workspace_root) / RELEASES_DIRECTORY / project


def release_path(workspace_root: Path, project: str, commit: str) -> Path:
    return releases_directory(workspace_root, project) / commit[:12]


SET_ASIDE_DIRECTORY = "set-aside"


def building_mark(release: Path) -> Path:
    return release.with_name(f"{release.name}.building")


def finish_release(release: Path) -> None:
    """The release was built and checked: it may be put in service again by going back."""
    building_mark(release).unlink(missing_ok=True)


def free_release_folder(workspace_root: Path, project: str, release: Path) -> Path | None:
    """Frees `release` for a new build and marks it as unfinished (see finish_release). A finished release found there is moved to the set-aside folder, which nothing prunes; the
    one in service is never touched. Returns where it went, or None when there was nothing to keep."""
    kept: Path | None = None
    release.parent.mkdir(parents=True, exist_ok=True)
    if release.exists():
        serving = in_service(workspace_root, project)
        if serving is not None and serving.resolve() == release.resolve():
            raise RuntimeError(f"{release} is the release in service")
        if building_mark(release).exists():
            _rmtree_best_effort(release)
        else:
            aside = state_directory(workspace_root) / SET_ASIDE_DIRECTORY / project
            aside.mkdir(parents=True, exist_ok=True)
            kept = aside / release.name
            number = 2
            while kept.exists():
                kept = aside / f"{release.name}-{number}"
                number += 1
            release.rename(kept)
    _retired_mark(release).unlink(missing_ok=True)
    building_mark(release).write_text("", encoding="utf-8")
    return kept


def previous_releases(workspace_root: Path, project: str) -> list[Path]:
    """The finished releases that are not in service, the newest first (empty when the project is not in the releases layout)."""
    serving = in_service(workspace_root, project)
    if serving is None:
        return []
    return [r for r in list_releases(workspace_root, project) if r.resolve() != serving.resolve() and not building_mark(r).exists()]


def _is_whole(release: Path) -> bool:
    """Whether the manifest of `release` can be read: a folder left half made is never put in service."""
    try:
        document = json.loads((release / _PROFILE.manifest_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(document, dict) and isinstance(document.get("version"), str)


def link_target(path: Path) -> Path | None:
    """Where the link at `path` points, or None when `path` is not a link (a real folder, or missing). Works for symbolic links and Windows junctions."""
    try:
        target = os.readlink(path)
    except (OSError, ValueError):
        return None
    if target.startswith("\\\\?\\"):   # Windows returns the extended-length form of a junction's target
        target = target[4:]
    target_path = Path(target)
    if not target_path.is_absolute():
        target_path = path.parent / target_path
    return target_path


def make_link(link: Path, target: Path) -> None:
    """Creates `link` pointing at the folder `target`: a junction on Windows (no administrator rights needed), a symbolic link elsewhere."""
    if os.name == "nt":
        # one command line with both paths quoted: a folder called "A&B" would split an unquoted one
        result = subprocess.run(f'cmd /d /s /c "mklink /J "{link}" "{target}""', capture_output=True, text=True, errors="replace", creationflags=NO_WINDOW)
        if result.returncode != 0:
            raise OSError((result.stdout + result.stderr).strip() or "mklink /J failed")
    else:
        os.symlink(target, link, target_is_directory=True)


def _remove_link(link: Path) -> None:
    if os.name == "nt":
        os.rmdir(link)   # removes the junction only, never what it points at
    else:
        link.unlink()


def _retired_mark(release: Path) -> Path:
    """Beside a release the person went back from: it is the last one `go_back` offers again and the first one cleaning deletes."""
    return release.with_name(f"{release.name}.retired")


def switch_link(link: Path, target: Path) -> None:
    """Points the existing link `link` at `target`. A new link is made beside it first; on POSIX the switch is one atomic rename, on Windows the old junction is removed and the new
    one renamed in its place (a window of two operations; the next run finishes it, see `heal_link`)."""
    fresh = link.with_name(f".{link.name}.link-new")
    if link_target(fresh) is not None:
        _remove_link(fresh)
    make_link(fresh, target)
    if os.name == "nt":
        before = link_target(link)
        _remove_link(link)
        for attempt in range(3):
            try:
                os.rename(fresh, link)
                return
            except OSError:
                if attempt == 2:   # the project never stays without its folder: the link goes back to what it was
                    if before is not None:
                        make_link(link, before)
                    _remove_link(fresh)
                    raise
                time.sleep(0.2)
    else:
        os.replace(fresh, link)


def heal_link(workspace_root: Path) -> list[str]:
    """Finishes a link switch a crash cut in two on Windows: the project's link is missing and the new one waits beside it."""
    actions: list[str] = []
    for fresh in workspace_root.glob(".*.link-new"):
        name = fresh.name[1:-len(".link-new")]
        link = workspace_root / name
        target = link_target(fresh)
        if target is not None and target.is_dir() and not link.exists() and link_target(link) is None:
            try:
                os.rename(fresh, link)
                actions.append(f"{name}: an interrupted switch of the release in service was finished")
            except OSError:
                pass
    return actions


def list_releases(workspace_root: Path, project: str) -> list[Path]:
    """The release folders of a project, the newest first."""
    directory = releases_directory(workspace_root, project)
    if not directory.is_dir():
        return []
    newest = sorted((p for p in directory.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    return sorted(newest, key=lambda p: _retired_mark(p).exists())   # the ones the person went back from come last


def in_service(workspace_root: Path, project: str) -> Path | None:
    """The release the project's link points at, when the project is in the releases layout."""
    target = link_target(workspace_root / project)
    if target is None:
        return None
    try:
        target.resolve().relative_to(releases_directory(workspace_root, project).resolve())
    except ValueError:
        return None
    return target


def prune_releases(workspace_root: Path, project: str, keep: int = DEFAULT_KEEP_RELEASES) -> list[Path]:
    """Deletes all but the newest `keep` releases of a project, never the one in service. Returns the ones deleted."""
    serving = in_service(workspace_root, project)
    serving_resolved = serving.resolve() if serving is not None else None
    removed: list[Path] = []
    kept = 0
    for release in list_releases(workspace_root, project):
        if serving_resolved is not None and release.resolve() == serving_resolved:
            kept += 1
            continue
        if kept < keep:
            kept += 1
            continue
        if keep_mark(release).exists():
            continue
        _rmtree_best_effort(release)
        removed.append(release)
    return removed


def activate(workspace_root: Path, project: str, path: Path, new_release: Path, journal, commit_of_current: str | None) -> Path | None:  # noqa: ANN001 - PromotionJournal
    """Puts `new_release` in service at `path`. When `path` is a link it is switched; when it is a real checkout that checkout is moved to its own release folder first. Returns the
    folder the previous installation is in now (None for a first install). Raises OSError after undoing what it had done when the link could not be made."""
    previous_link = link_target(path)
    if previous_link is not None:
        switch_link(path, new_release)
        return previous_link
    if not path.exists():
        make_link(path, new_release)
        return None
    commit = commit_of_current or "unknown"
    moved = release_path(workspace_root, project, commit)
    number = 2
    while moved.exists():
        moved = releases_directory(workspace_root, project) / f"{commit[:12]}-{number}"
        number += 1
    moved.parent.mkdir(parents=True, exist_ok=True)
    if backup_history(workspace_root, project, path) is None:
        raise OSError("a backup of the history of the current checkout could not be written, so it was not moved")
    journal.begin(Promotion(project, str(path), str(new_release), str(moved), "begun"))
    try:
        path.rename(moved)
    except OSError:   # the folder is in use (the running updater on Windows): nothing moved, the checkout flow takes over
        journal.complete()
        raise
    journal.advance("backed_up")
    try:
        make_link(path, new_release)
    except OSError:
        moved.rename(path)
        journal.complete()
        raise
    journal.advance("promoted")
    journal.complete()
    return moved


def verify_in_service(workspace_root: Path, project: str, release: Path, expected_commit: str) -> str | None:
    """The check made right after a link was switched, on what a program will really meet: the project's path leads to the new release, its manifest is there and can be read, and the
    commit that is checked out is the one that was built. Returns what is wrong in one sentence, or None when all is well."""
    link = workspace_root / project
    target = link_target(link)
    if target is None:
        return "the project's path is not a link to a release"
    try:
        if target.resolve() != release.resolve():
            return "the project's path leads to another release than the new one"
    except OSError as exc:
        return f"the new release cannot be reached ({exc})"
    manifest = link / _PROFILE.manifest_file
    try:
        document = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"the manifest of the new release cannot be read ({exc.__class__.__name__})"
    if not isinstance(document, dict) or not isinstance(document.get("version"), str):
        return "the manifest of the new release has no version"
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=link, capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "the commit of the new release cannot be read"
    if expected_commit and not head.startswith(expected_commit[:12]):
        return "the new release is not at the commit that was built"
    return None


def revert_to(workspace_root: Path, project: str, previous: Path | None, new_release: Path) -> str:
    """Undoes a switch whose check failed: the link goes back to the release that was in service, or - for a project that had none - the link is removed. The release that failed is
    deleted either way. Returns what was done, in one sentence."""
    link = workspace_root / project
    if previous is not None and previous.is_dir():
        switch_link(link, previous)
        what = f"{project} is back on the release it was on ({previous.name})"
    else:
        if link_target(link) is not None:
            _remove_link(link)
        what = f"{project} was not put in service"
    _rmtree_best_effort(new_release)
    return what


def go_back(workspace_root: Path, project: str) -> str:
    """Switches the link of `project` to the newest release that is not the one in service. Raises RuntimeError when there is none."""
    serving = in_service(workspace_root, project)
    if serving is None:
        raise RuntimeError(f"{project} is not in the releases layout")
    others = [r for r in previous_releases(workspace_root, project) if _is_whole(r)]
    if not others:
        raise RuntimeError(f"{project} has no previous release to go back to")
    switch_link(workspace_root / project, others[0])
    _retired_mark(others[0]).unlink(missing_ok=True)
    _retired_mark(serving).write_text("", encoding="utf-8")
    return f"{project}: the release {others[0].name} is back in service (the one it replaces, {serving.name}, is kept)"
