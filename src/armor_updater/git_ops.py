# =============================================================================
# ARMOR-UPDATER - Running git and reading a revision: git_ops.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Running a child process without ever raising, and reading the manifest or the branch of a checkout through git."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from .project_manifest import ManifestValidationError, ProjectManifest, parse_manifest
from .registry import ProjectEntry
from .console_flags import NO_WINDOW, headless
from .settings import load_settings
from .updater_core import PROFILE as _PROFILE

#: The seconds a step may take before it is ended with everything it started: a git command (a fetch or a clone over a bad line) and anything else, which is a project's own build or
#: test script. Changed with "git_timeout_s" and "build_timeout_s" in the settings file; 0 means no limit.
DEFAULT_GIT_TIMEOUT_S = 600
DEFAULT_BUILD_TIMEOUT_S = 3600
TIMEOUT_EXIT = 124


def step_timeout(cmd: list[str]) -> float | None:
    """The limit of one step, or None for no limit. Anything but a number of zero or more in the settings leaves the default."""
    is_git = bool(cmd) and cmd[0] == "git"
    name, default = ("git_timeout_s", DEFAULT_GIT_TIMEOUT_S) if is_git else ("build_timeout_s", DEFAULT_BUILD_TIMEOUT_S)
    value = load_settings().get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        value = default
    return float(value) or None


def _end_tree(process: "subprocess.Popen[Any]") -> None:
    """Ends a child and everything it started: a build script leaves npm, a compiler or a server behind, and each of them holds the pipes the updater reads."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False, timeout=30, creationflags=NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    process.kill()


def _run(
    cmd: list[str], cwd: Path, *, capture_output: bool = False, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, Any] = {"cwd": str(cwd), "check": False}
    if capture_output:
        kwargs.update({"capture_output": True, "text": True, "errors": "replace"})   # a character the console cannot hold must not turn a finished step into an error
        if cmd[0] == "git":
            kwargs["encoding"] = "utf-8"   # git writes UTF-8 whatever the code page of the console is
    # The GUI is started with pythonw on Windows. Do not let git or a child build script create a surprise console while its output is captured for the in-window checkpoint log.
    if os.name == "nt" and (capture_output or headless()):
        kwargs["creationflags"] = NO_WINDOW
    kwargs.pop("check")
    if env:
        kwargs["env"] = {**os.environ, **env}
    if kwargs.pop("capture_output", False):
        kwargs.update({"stdout": subprocess.PIPE, "stderr": subprocess.PIPE})
    typed = None
    if os.name == "nt":
        # Ecosystem .bat files finish with `pause` when an operator double-clicks them. Here they run as a child, so give them one harmless newline and never leave a hidden child
        # waiting for a keypress (also without a captured output: the Tk window starts them too).
        typed = "\n"
        kwargs["stdin"] = subprocess.PIPE
        kwargs.setdefault("text", True)
    else:
        kwargs["stdin"] = subprocess.DEVNULL
        kwargs["start_new_session"] = True   # a group of its own, so that a step that hangs is ended with all it started
    limit = step_timeout(cmd)
    try:
        process = subprocess.Popen(cmd, **kwargs)
    except OSError as error:   # git or the shell is not there, the folder is not usable
        return subprocess.CompletedProcess(cmd, 127, stdout="", stderr=f"{type(error).__name__}: {error}")
    try:
        out, err = process.communicate(typed, timeout=limit)
    except subprocess.TimeoutExpired:
        _end_tree(process)
        try:
            out, err = process.communicate(timeout=10)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            out, err = "", ""
        said = f"the step took longer than {limit:g} s and was ended (setting {'git_timeout_s' if cmd[0] == 'git' else 'build_timeout_s'})"
        return subprocess.CompletedProcess(cmd, TIMEOUT_EXIT, stdout=out or "", stderr=f"{err or ''}\n{said}".strip())
    except BaseException:   # the person stopped the updater: nothing of the step is left running
        _end_tree(process)
        raise
    return subprocess.CompletedProcess(cmd, process.returncode, stdout=out, stderr=err)


def _command_output(result: subprocess.CompletedProcess[str]) -> str:
    """Compact child evidence when a GUI captured it: the full command output stays in the process result while the desktop surface keeps a bounded, readable activity trace."""
    return "\n".join(part for part in (result.stdout, result.stderr) if part).strip()


def _rev_parse(path: Path, revision: str) -> str:
    return subprocess.run(["git", "rev-parse", revision], cwd=str(path), check=False, capture_output=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stdout.strip()


def _validated_manifest_text(text: str, entry: ProjectEntry) -> ProjectManifest:
    """The repository-owned manifest used as an update precondition: the revision must still identify itself as the selected project."""
    return parse_manifest(text, expected_name=entry.name)


def _manifest_from_revision(path: Path, revision: str, entry: ProjectEntry) -> ProjectManifest:
    """Read a manifest from Git without modifying the working tree."""
    result = subprocess.run(
        ["git", "show", f"{revision}:{_PROFILE.manifest_file}"],
        cwd=str(path),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    if result.returncode != 0:
        raise ManifestValidationError(f"candidate revision has no readable {_PROFILE.manifest_file}")
    return _validated_manifest_text(result.stdout, entry)


def _wrong_branch_message(path: Path, entry: ProjectEntry) -> str:
    """A message when the checkout sits on a branch other than the repository's default one (the update fetches the remote default branch, so merging it there would mix
    branches), else an empty string. A detached HEAD, or a default branch that cannot be told, is not refused."""
    current = _run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=path, capture_output=True)
    if current.returncode != 0:
        return ""
    branch = (current.stdout or "").strip()
    expected = ""
    remote_head = _run(["git", "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"], cwd=path, capture_output=True)
    if remote_head.returncode == 0:
        expected = (remote_head.stdout or "").strip().removeprefix("origin/")
    expected = expected or entry.default_branch
    if branch and expected and branch != expected:
        return f"{path} is on branch '{branch}', not the default branch '{expected}' - switch back to '{expected}' before updating"
    return ""
