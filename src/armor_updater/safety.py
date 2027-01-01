# =============================================================================
# ARMOR-UPDATER - What is checked around an update: safety.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Checks and care that surround an update and do not belong to one layout: work git would not carry over, room on the disk, the leftovers of a run that was cut and the
published files of a checkout that a new version does not have."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .console_flags import NO_WINDOW
from .promotion import disk_used, keep_mark, state_directory
from .releases import RELEASES_DIRECTORY, in_service, building_mark
from .settings import load_settings
from .staging import _real_untracked_paths, _rmtree_best_effort

#: Room that has to stay free on the disk besides a copy of the installed project; "min_free_mb" in the settings, 0 switches the check off.
DEFAULT_MIN_FREE_MB = 500
#: The staging folders this updater makes in the workspace: `.<project>.clone-<32 hex>` and `.<project>.update-<32 hex>`.
_STAGING_NAME = re.compile(r"\.[A-Za-z0-9][A-Za-z0-9._-]*\.(?:clone|update)-[0-9a-f]{32}")
#: A folder of published versions inside `dist`: `release-1.2.3`, `v1.2.3`, `1.2.3-board`.
_RELEASE_FOLDER = re.compile(r"(?:release[-_].*|v?\d+\.\d+(?:\.\d+)*(?:[-_+].*)?)", re.IGNORECASE)
#: Files a build does not name anew at every run: losing the only copy of one matters.
_PACKAGE_SUFFIXES = (".zip", ".gz", ".tgz", ".xz", ".7z", ".apk", ".aab", ".bin", ".exe", ".msi", ".deb", ".whl", ".img", ".sha256", ".sig")


def _git(path: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(["git", *args], cwd=str(path), capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW, timeout=120)


def local_work(path: Path) -> str:
    """What a new clone of `path` would leave behind: stashed changes and local branches with commits that are on no remote. Empty when there is nothing."""
    found: list[str] = []
    if _git(path, "rev-parse", "--quiet", "--verify", "refs/stash").returncode == 0:
        found.append("stashed changes (git stash)")
    current = _git(path, "symbolic-ref", "--quiet", "HEAD").stdout.strip()
    for ref in _git(path, "for-each-ref", "--format=%(refname)", "refs/heads").stdout.split():
        if ref == current:
            continue
        if _git(path, "rev-list", "--count", ref, "--not", "--remotes", "HEAD").stdout.strip() not in ("", "0"):
            found.append(f"the local branch {ref.removeprefix('refs/heads/')}")
    return ", ".join(found)


def min_free_mb() -> int:
    value = load_settings().get("min_free_mb", DEFAULT_MIN_FREE_MB)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else DEFAULT_MIN_FREE_MB


def space_problem(workspace_root: Path, installed: Path | None = None) -> tuple[int, int] | None:
    """(needed MB, free MB) when a new copy does not fit: the size of the installed folder (a release is a whole clone plus its build) plus the reserve. None when it fits."""
    reserve = min_free_mb()
    if reserve == 0:
        return None
    needed = reserve * 1024 * 1024 + (disk_used(installed) if installed is not None and installed.is_dir() else 0)
    folder = workspace_root if workspace_root.is_dir() else workspace_root.parent
    free = shutil.disk_usage(folder).free
    if free >= needed:
        return None
    return needed // (1024 * 1024), free // (1024 * 1024)


def remove_leftovers(workspace_root: Path) -> list[str]:
    """Removes what a run that was cut left behind: its staging folders and the releases whose build never finished. Only to be called with the workspace lock held and after an
    interrupted promotion has been healed. Returns what it removed."""
    removed: list[Path] = []
    if workspace_root.is_dir():
        removed += [p for p in workspace_root.iterdir() if _STAGING_NAME.fullmatch(p.name) and p.is_dir() and not p.is_symlink()]
    releases_root = state_directory(workspace_root) / RELEASES_DIRECTORY
    if releases_root.is_dir():
        for project in (p for p in releases_root.iterdir() if p.is_dir()):
            serving = in_service(workspace_root, project.name)
            for release in (p for p in project.iterdir() if p.is_dir()):
                if building_mark(release).exists() and (serving is None or serving.resolve() != release.resolve()):
                    removed.append(release)
    actions: list[str] = []
    for folder in removed:
        _rmtree_best_effort(folder)
        if not folder.exists():
            building_mark(folder).unlink(missing_ok=True)
            actions.append(f"the leftover of an interrupted run was removed: {folder.name}")
    return actions


def _dist_parts(rel_path: str) -> tuple[str, ...]:
    """The parts after the `dist` folder of a path, or () when it is not under one (or is under a folder a build or a package manager fills)."""
    parts = Path(rel_path).parts
    if "dist" not in parts or {"node_modules", ".venv", "venv", "target"} & set(parts):
        return ()
    return parts[parts.index("dist") + 1:]


def carry_published(old_path: Path, new_path: Path) -> int:
    """Copies the published versions kept in `dist/<version>/` that the new copy does not have. Called after the build, so the build never sees them and what it made wins."""
    carried = 0
    for rel_path in _real_untracked_paths(old_path):
        after = _dist_parts(rel_path)
        source, destination = old_path / rel_path, new_path / rel_path
        if len(after) < 2 or not _RELEASE_FOLDER.fullmatch(after[0]) or not source.is_file() or destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        carried += 1
    return carried


def left_behind(old_path: Path, new_path: Path) -> list[str]:
    """The packages under a `dist` folder of the old copy that the new one does not have."""
    return sorted(
        rel_path for rel_path in _real_untracked_paths(old_path)
        if _dist_parts(rel_path) and rel_path.lower().endswith(_PACKAGE_SUFFIXES) and (old_path / rel_path).is_file() and not (new_path / rel_path).exists()
    )


def keep_previous(previous: Path, files: list[str]) -> str:
    """Marks the previous copy so that no cleaning deletes it, and says which files are only there."""
    keep_mark(previous).write_text("\n".join(files), encoding="utf-8")
    shown = ", ".join(files[:3]) + (f" (+{len(files) - 3} more)" if len(files) > 3 else "")
    return f"files under dist are only in {previous} ({shown}); that copy is never deleted by the updater"
