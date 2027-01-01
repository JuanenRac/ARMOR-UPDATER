# =============================================================================
# ARMOR-UPDATER - Entry point: main.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Runs on the real CM5, on the user's own Windows/Linux/macOS dev machine,
# or anywhere else with the same ecosystem checkout layout - every project
# as a sibling directory under one workspace root, same assumption build-
# frontend.sh/a sibling project's own discovery already make.
#
# Bare invocation (no arguments, or double-clicked) launches the QML desktop
# GUI (qt_gui.py, PySide6/Qt Quick) on a workstation or CM5 desktop/VNC
# session.  The old Tkinter shell stays as a compatibility fallback only when
# the optional GUI package was not installed. `--cli` switches to the
# headless argparse CLI below, with three subcommands:
#   status              - what's installed, what version, what's on GitHub
#   install <project>   - clone + build ONE project that isn't installed yet
#   update  <project>   - pull + rebuild ONE project that IS installed
# install/update are deliberately separate from status and always take an
# explicit project name - the CLI has no "update everything" (the window does
# offer ordered batches) - see install.py's own header comment for why.
#
# GUI imports are only attempted after --cli has been ruled out.  A genuinely
# headless CM5 therefore never needs Qt, tkinter or a display to run
# `armor-updater --cli status`.
# =============================================================================
from __future__ import annotations

import argparse
import contextlib
import http.client
import json
import os
import sys
from pathlib import Path
from typing import Any

from . import __version__, common_gate, services, settings
from .git_ops import _run
from .project_manifest import ManifestValidationError, parse_manifest
from .registry import entry_from_manifest
from .detect import LocalStatus, discover_workspace
from .updater_core import COMMON_REPO
from .github_client import MissingTokenError, RemoteStatus, discover_remote_projects, fetch_all
from .install import backup_summary, install_or_update, restore_previous_copy
from .notify import check_url, send, summarize
from .releases import RELEASES_DIRECTORY
from .updater_core import PROFILE
from .signature import current_policy
from .toolchain import check_tools, format_findings


#: What `launch_qt_gui` returns when the QML of the window does not load.
QML_NOT_LOADED = 3


class WorkspaceUnknown(RuntimeError):
    """The updater cannot tell which folder holds the projects."""


def _folder_of_the_projects(checkout: Path) -> Path:
    """The parent of the checkout; for a checkout that is a release (<workspace>/.armor-updater/releases/<project>/<commit>, where the link of an updated updater leads) the
    workspace itself."""
    parents = checkout.parents
    if len(parents) > 3 and parents[1].name == RELEASES_DIRECTORY and parents[2].name == PROFILE.state_directory:
        return parents[3]
    return checkout.parent


def default_workspace_root() -> Path:
    """The folder that holds the projects: the parent of this checkout when the updater runs from its own checkout, as every ecosystem project is a sibling of the others under
    one parent. Installed as a package (site-packages) there is no such parent: then the workspace named by the environment variable ARMOR_WORKSPACE, or the one chosen before in
    the window, is used, and without either the commands stop with a message instead of cloning into the folders of the Python environment. `--workspace` always wins."""
    checkout = Path(__file__).resolve().parents[2]
    try:
        manifest = json.loads((checkout / "armor.project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    if manifest.get("name") == "ARMOR-UPDATER":
        return _folder_of_the_projects(checkout)
    configured = os.environ.get("ARMOR_WORKSPACE")
    if configured and Path(configured).is_dir():
        return Path(configured).resolve()
    saved = settings.get_saved_workspace_root()
    if saved is not None:
        return saved
    raise WorkspaceUnknown("this updater is not running from its own checkout: give the folder that holds the projects with --workspace, or set ARMOR_WORKSPACE")


def resolve_workspace_root() -> Path:
    """Real user request: the GUI's "Browse" used to reset back to
    `default_workspace_root()` on every single launch, with no way to
    remember a different one. Prefers a previously chosen, still-real
    directory (`settings.get_saved_workspace_root()` already refuses a
    saved path that no longer exists) over the parent-directory
    heuristic - used only by the GUI launch paths below; `--cli`
    subcommands keep resolving `default_workspace_root()` directly so a
    script's own behavior never depends on a GUI preference saved on the
    same machine.
    """
    return settings.get_saved_workspace_root() or default_workspace_root()


def _state_label(local: LocalStatus, remote: RemoteStatus | None) -> str:
    if not local.installed:
        return "not installed"
    if local.version is None:
        return "unknown (local)"
    if remote is None:
        return "installed (not checked)"
    if remote.version is None:
        return f"installed, GitHub unknown ({remote.error})"
    if local.version < remote.version:
        return "OUTDATED"
    if remote.version < local.version:
        return "ahead of GitHub"
    return "up to date"


def _local_commit(path: Path) -> str | None:
    """The commit checked out in `path`, read from its git folder without starting git."""
    try:
        head = (path / ".git" / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        name = head[5:]
        ref = path / ".git" / name
        if ref.is_file():
            return ref.read_text(encoding="utf-8").strip()
        for line in (path / ".git" / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + name):
                return line.split()[0]
    except OSError:
        pass
    return None


def _workspace_root(args: argparse.Namespace) -> Path:
    return Path(args.workspace).resolve() if args.workspace else default_workspace_root()


def _common_notices(locals_: list[LocalStatus]) -> list[common_gate.CommonNotice]:
    """The projects that ask for a newer shared contracts repository than the installed one (a notice only, never a hold)."""
    installed = next((str(ls.version) for ls in locals_ if ls.installed and ls.version and ls.entry.name == COMMON_REPO), None)
    return common_gate.notices_for(((ls.entry.name, ls.entry.min_common) for ls in locals_), installed, settings.min_common_mode())


def cmd_status(args: argparse.Namespace) -> int:
    workspace_root = _workspace_root(args)
    # Real bug fixed here, found while adding --json: this line (and the
    # --offline notice below) printed to stdout unconditionally, ahead of
    # everything else - the exact opposite of what --json promises a
    # script piping this output into `json.loads()`. Every diagnostic
    # stdout print in this function is now gated on `not args.json`;
    # informational GitHub-check messages already went to stderr, so
    # those needed no change.
    github_failed = False
    if not args.json:
        print(f"Workspace root: {workspace_root}")
    local_discovery = discover_workspace(workspace_root)
    local_by_name = {status.entry.name: status for status in local_discovery.projects}

    remotes: dict[str, RemoteStatus] = {}
    if not args.offline:
        print("Checking GitHub repository manifests...", file=sys.stderr)
        try:
            remote_discovery = discover_remote_projects()
            remotes = {status.entry.name: status for status in remote_discovery.projects}
            for error in remote_discovery.errors:
                print(f"WARNING: {error}", file=sys.stderr)
        except MissingTokenError as exc:
            github_failed = True
            # Every A.R.M.O.R. repository is public, so discover_remote_projects()
            # never raises this by default - it only fires for a private fork
            # that opted into requiring a token. Report local-only state
            # instead of crashing either way.
            print(f"WARNING: {exc}", file=sys.stderr)
        except RuntimeError as exc:
            github_failed = True
            # A real, transient GitHub failure (rate limit, network) with a
            # token that IS present. Raw version reads still let an
            # existing local workspace report updates.
            print(f"WARNING: remote discovery unavailable: {exc}", file=sys.stderr)
            try:
                remotes = fetch_all([status.entry for status in local_discovery.projects])
            except MissingTokenError:
                pass
    elif not args.json:
        print("(--offline: not checking GitHub - showing local state only)")

    entries = {name: status.entry for name, status in local_by_name.items()}
    entries.update({name: status.entry for name, status in remotes.items()})
    locals_ = [
        local_by_name.get(
            name,
            LocalStatus(entry=entry, path=workspace_root / name, installed=False, version=None),
        )
        for name, entry in sorted(entries.items(), key=lambda item: item[0].casefold())
    ]

    # whether GitHub answered for what is installed: "no news" and "could not ask" are different things
    asked = [ls for ls in locals_ if ls.installed]
    unanswered = [ls.entry.name for ls in asked if ls.entry.name not in remotes or remotes[ls.entry.name].version is None]
    github_ok = not args.offline and not (unanswered or (github_failed and not asked))

    common_notices = _common_notices(locals_)
    for notice in common_notices:
        print(f"WARNING: {common_gate.describe(notice, COMMON_REPO)}", file=sys.stderr)

    if args.json:
        # Real, scripting-friendly shape - every field the human-readable
        # table below also shows, plus the real local checkout path (not
        # printed by the table at all) - never a second, independently-
        # drifting summary of the same discovery data.
        payload = {
            "workspace_root": str(workspace_root),
            "offline": bool(args.offline),
            "github_ok": github_ok,
            "github_unanswered": [] if args.offline else unanswered,
            "projects": [
                {
                    "name": ls.entry.name,
                    "maturity": ls.entry.maturity,
                    "role": ls.entry.role,
                    "stack": ls.entry.stack,
                    "installed": ls.installed,
                    "path": str(ls.path),
                    "local_version": str(ls.version) if ls.version else None,
                    "github_version": str(remotes[ls.entry.name].version) if ls.entry.name in remotes and remotes[ls.entry.name].version else None,
                    "state": _state_label(ls, remotes.get(ls.entry.name)),
                    "local_commit": _local_commit(ls.path) if ls.installed else None,
                    "github_commit": (remotes[ls.entry.name].commit or None) if ls.entry.name in remotes else None,
                }
                for ls in locals_
            ],
        }
        installed_count = sum(1 for ls in locals_ if ls.installed)
        outdated_count = sum(1 for ls in locals_ if _state_label(ls, remotes.get(ls.entry.name)) == "OUTDATED")
        payload["installed_count"] = installed_count
        payload["outdated_count"] = outdated_count
        payload["total"] = len(locals_)
        payload["common_notices"] = [notice.as_dict() for notice in common_notices]
        copies, copies_bytes = backup_summary(workspace_root)
        payload["backups"] = {"count": copies, "bytes": copies_bytes}
        payload["signature_policy"] = current_policy().mode
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    name_w = max((len(p.name) for p in entries.values()), default=7) + 2
    # Dynamic like name_w above - a fixed width silently ran stack values
    # like "python-qtquick" (14 chars) straight into the LOCAL column with
    # no separating space the moment a stack name grew past the old fixed 12.
    stack_w = max((len(p.stack) for p in entries.values()), default=5) + 2
    # Also dynamic: the `role` of a manifest is free text (a whole sentence in several repositories), and a fixed width would run it into the STACK column.
    role_w = max((len(p.role) for p in entries.values()), default=4) + 2
    header = f"{'PROJECT':<{name_w}}{'MATURITY':<13}{'ROLE':<{role_w}}{'STACK':<{stack_w}}{'LOCAL':<10}{'GITHUB':<10}{'STATE'}"
    print(header)
    print("-" * len(header))

    outdated = 0
    for ls in locals_:
        remote = remotes.get(ls.entry.name)
        local_v = str(ls.version) if ls.version else ("-" if not ls.installed else "?")
        remote_v = str(remote.version) if remote and remote.version else ("-" if args.offline else "?")
        state = _state_label(ls, remote)
        if state == "OUTDATED":
            outdated += 1
        print(
            f"{ls.entry.name:<{name_w}}{ls.entry.maturity:<13}{ls.entry.role:<{role_w}}"
            f"{ls.entry.stack:<{stack_w}}{local_v:<10}{remote_v:<10}{state}"
        )

    print()
    installed_count = sum(1 for ls in locals_ if ls.installed)
    print(f"{installed_count}/{len(locals_)} installed, {outdated} outdated" + (" (GitHub not checked)" if args.offline else ""))
    if outdated:
        print("Run `armor-updater update <project>` to update one by hand - never automatic, see this tool's own README.")
    copies, copies_bytes = backup_summary(workspace_root)
    if copies:
        print(f"Previous copies kept: {copies} ({copies_bytes / 1024 / 1024:.1f} MB) - `armor-updater --cli backups` lists them, `rollback <project>` restores the newest.")
    policy = current_policy()
    print("Signature policy: " + ("require - an unsigned revision is refused." if policy.required else "warn - an unsigned revision is installed and reported."))
    if args.notes:
        print("\nNotes (what's actually real per project, from its own manifest):")
        for ls in locals_:
            entry = ls.entry
            parent_suffix = f" (child of {entry.parent})" if entry.parent else ""
            print(f"\n{entry.name} [{entry.family}{parent_suffix}]")
            print(f"  {entry.notes or '(no notes recorded for this project yet)'}")
            if entry.tech:
                print(f"  Tech: {', '.join(entry.tech)}")
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    return _install_or_update(args, expect_installed=False)


def cmd_update(args: argparse.Namespace) -> int:
    return _install_or_update(args, expect_installed=True)


def _find_entry(workspace_root: Path, name: str, *, remote_first: bool):
    """The entry of a project: from the checkout when it is there, from GitHub otherwise. Returns (entry, error message)."""
    local_discovery = discover_workspace(workspace_root)
    entry = {status.entry.name: status.entry for status in local_discovery.projects}.get(name)
    if entry is None or remote_first:
        try:
            remote_discovery = discover_remote_projects()
        except RuntimeError as exc:
            return entry, f"Unable to discover GitHub projects: {exc}"
        entry = {status.entry.name: status.entry for status in remote_discovery.projects}.get(name, entry)
    return entry, None


def cmd_notify(args: argparse.Namespace) -> int:
    """For a scheduled task: say which projects are outdated and, with --ntfy-url, send the same text to a ntfy topic. Nothing is installed. Silent when nothing is outdated.
    Exit 0 when it ran (outdated or not), 2 when GitHub could not be asked or the message could not be sent."""
    import io

    if args.ntfy_url:
        try:
            check_url(args.ntfy_url)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        code = cmd_status(argparse.Namespace(workspace=args.workspace, offline=False, notes=False, json=True))
    try:
        payload = json.loads(captured.getvalue())
    except ValueError:
        payload = None
    if not isinstance(payload, dict):   # not JSON, or JSON that is not an object (null, a list, a text)
        print("The status of the projects could not be read.", file=sys.stderr)
        return 2
    if code != 0 or payload.get("offline"):
        return 2
    failed = payload.get("github_ok") is False
    if failed:
        print("GitHub could not be asked about every installed project: this is not a clean check.", file=sys.stderr)
    message = summarize(payload)
    if message is None:
        return 2 if failed else 0
    title, body = message
    print(title)
    print(body)
    if args.ntfy_url:
        try:
            status = send(args.ntfy_url, title, body)
        except (OSError, http.client.HTTPException) as error:   # no network, a refused or cut connection
            print(f"The notification could not be sent: {error}", file=sys.stderr)
            return 2
        if not 200 <= status < 300:
            print(f"The notification was refused: HTTP {status}", file=sys.stderr)
            return 2
    return 2 if failed else 0


def cmd_tools(args: argparse.Namespace) -> int:
    """Which build tools the stack of a project needs and which are missing here. Reads only; exit 0 when all are there, 1 when one is missing or old, 2 for an unknown project."""
    entry, problem = _find_entry(_workspace_root(args), args.project, remote_first=False)
    if entry is None:
        print(problem or f"Unknown ecosystem project: {args.project!r}", file=sys.stderr)
        return 2
    findings = check_tools(entry)
    for line in format_findings(entry, findings):
        print(line)
    return 1 if any(f.status != "ok" for f in findings) else 0


def _install_or_update(args: argparse.Namespace, *, expect_installed: bool) -> int:
    """Runs install or update. With --json the human lines go to stderr and stdout carries ONE JSON object (project, action, ok, error, results[]) for a script or the server."""
    if not getattr(args, "json", False):
        return _install_or_update_run(args, expect_installed=expect_installed, report=None)
    report: dict[str, object] = {"project": args.project, "action": "update" if expect_installed else "install", "ok": False, "error": "", "results": []}
    with _stdout_to_stderr():
        code = _install_or_update_run(args, expect_installed=expect_installed, report=report)
    report["ok"] = code == 0
    print(json.dumps(report, ensure_ascii=False))
    return code


@contextlib.contextmanager
def _stdout_to_stderr():
    """Sends what this process AND its children write to standard output to standard error: a redirect inside Python does not reach git or a build script."""
    sys.stdout.flush()
    try:
        saved = os.dup(1)
        os.dup2(2, 1)
    except OSError:   # no standard streams (a window without a console)
        saved = None
    try:
        with contextlib.redirect_stdout(sys.stderr):
            yield
    finally:
        if saved is not None:
            os.dup2(saved, 1)
            os.close(saved)


def _fail(report: dict[str, object] | None, message: str) -> int:
    print(message, file=sys.stderr)
    if report is not None:
        report["error"] = (str(report["error"]) + " " + message).strip()
    return 1


def _install_or_update_run(args: argparse.Namespace, *, expect_installed: bool, report: dict[str, object] | None) -> int:
    workspace_root = _workspace_root(args)
    local_discovery = discover_workspace(workspace_root)
    local_by_name = {status.entry.name: status.entry for status in local_discovery.projects}
    entry = local_by_name.get(args.project)

    # GitHub discovery makes a just-added manifest project installable without
    # an updater release or a hard-coded registry row.
    bundle = getattr(args, "bundle", None)
    if bundle:
        bundle = str(Path(bundle).resolve())
        if not Path(bundle).is_file():
            return _fail(report, f"No such bundle: {bundle}")
        if entry is None:
            entry, problem = _entry_from_bundle(bundle, args.project)
            if entry is None:
                return _fail(report, problem)
    elif entry is None or not expect_installed:
        try:
            remote_discovery = discover_remote_projects()
        except RuntimeError as exc:
            return _fail(report, f"Unable to discover GitHub projects: {exc}")
        remote_by_name = {status.entry.name: status.entry for status in remote_discovery.projects}
        entry = remote_by_name.get(args.project, entry)

    if entry is None:
        return _fail(report, f"Unknown ecosystem project: {args.project!r}. The project must expose a valid armor.project.json on GitHub.")

    path = workspace_root / entry.name
    already_installed = path.is_dir()
    if expect_installed and not already_installed:
        return _fail(report, f"{entry.name} isn't installed yet at {path} - use `install`, not `update`, the first time.")
    if not expect_installed and already_installed:
        return _fail(report, f"{entry.name} already exists at {path} - use `update`, not `install`, for an existing checkout.")

    if entry.note:
        print(f"Note: {entry.note}")
    if getattr(args, "check_tools", False):
        for line in format_findings(entry, check_tools(entry)):
            print(f"Tools: {line}")
    print(f"{'Updating' if expect_installed else 'Installing'} {entry.name} into {workspace_root} ...")

    service = services.name_of(entry)
    if expect_installed and service:
        print(f"Note: {entry.name} runs as a service ({service}); restart it after the update. While it restarts, alarm, cameras or solar may be unattended.")
    from_bundle: dict[str, Any] = {"source": bundle} if bundle else {}
    results = install_or_update(entry, workspace_root, build=not args.no_build, **from_bundle)
    ok = all(r.ok for r in results)
    for r in results:
        print(("OK  " if r.ok else "FAIL ") + r.message)
    if report is not None:
        report["results"] = [{"ok": r.ok, "message": r.message, "code": r.code, "params": dict(r.params), "unsigned": r.unsigned, "skipped": r.skipped} for r in results]
    return 0 if ok else 1


def _entry_from_bundle(bundle: str, name: str):
    """The entry of a project that is not installed, read from the manifest inside a git bundle: installing without Internet asks GitHub nothing. Returns (entry, error)."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="armor-bundle-") as scratch:
        clone = Path(scratch) / "clone"
        done = _run(["git", "clone", "--quiet", "--no-checkout", bundle, str(clone)], cwd=Path(scratch), capture_output=True)
        if done.returncode != 0:
            return None, f"the bundle could not be read (make it with `git bundle create file.bundle --all`): {(done.stderr or '').strip()[-200:]}"
        shown = _run(["git", "show", f"HEAD:{PROFILE.manifest_file}"], cwd=clone, capture_output=True)
        try:
            return entry_from_manifest(parse_manifest(shown.stdout or "", expected_name=name)), ""
        except ManifestValidationError as error:
            return None, f"the bundle does not hold {name}: {error}"


def cmd_rollback(args: argparse.Namespace) -> int:
    """Puts the previous version of a project back: the previous release in the releases layout, else the newest backup (the checkout that is there becomes the newest backup, so
    a rollback can itself be undone)."""
    result = restore_previous_copy(_workspace_root(args), args.project)
    if not result.ok:
        print(result.message, file=sys.stderr)
        return 1
    print(result.message)
    return 0


def cmd_android(args: argparse.Namespace) -> int:
    """Checks the APK of the phone app against the hash its release publishes and (with --apply) installs it over the previous version on one phone connected with adb."""
    import tempfile
    from . import android_apk
    with tempfile.TemporaryDirectory(prefix="armor-apk-") as scratch:
        try:
            if args.apk:
                apk, published = Path(args.apk), args.sha256 or ""
                if not published and args.sha256_file:
                    published = android_apk.expected_hash(Path(args.sha256_file).read_text(encoding="utf-8", errors="replace")) or ""
            else:
                tag, assets = android_apk.release_assets(args.project)
                chosen = android_apk.choose_assets(assets)
                if chosen is None:
                    print(f"the newest release of {args.project} has no single .apk with its .sha256 next to it: nothing to install", file=sys.stderr)
                    return 1
                apk = Path(scratch) / "release.apk"   # a name of our own: the one in the release is not used as a path
                apk.write_bytes(android_apk._fetch(assets[chosen[0]]))
                published = android_apk.expected_hash(android_apk._fetch(assets[chosen[1]]).decode("utf-8", errors="replace")) or ""
                print(f"release {tag}: {chosen[0]}")
        except (OSError, ValueError) as error:
            print(f"the APK could not be fetched: {error}", file=sys.stderr)
            return 1
        outcome = android_apk.install_apk(apk, published, apply=args.apply, serial=args.serial or "", cert_sha256=args.cert_sha256 or "", trusted=android_apk.trusted_signers(args.project), allow_unpinned=args.allow_unpinned, adb=args.adb, apksigner=args.apksigner or "")
    for step in outcome.steps:
        print(step)
    for warning in outcome.warnings:
        print(f"warning: {warning}")
    if not outcome.ok:
        print(outcome.refusal, file=sys.stderr)
        return 1
    return 0


def cmd_backups(args: argparse.Namespace) -> int:
    """Lists the backups of the replaced checkouts (with the disk each takes) and, with --prune N, keeps only the newest N of every project."""
    from .promotion import BACKUPS_DIRECTORY, WorkspaceBusy, WorkspaceLock, disk_used, list_backups, plain_project_name, prune_backups, state_directory
    if args.project:
        try:
            plain_project_name(args.project)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 1
    workspace_root = _workspace_root(args)
    root = state_directory(workspace_root) / BACKUPS_DIRECTORY
    projects = [args.project] if args.project else sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    total = 0
    try:
        with WorkspaceLock(workspace_root):
            for project in projects:
                if args.prune is not None:
                    for removed in prune_backups(workspace_root, project, max(0, args.prune)):
                        print(f"deleted {removed}")
                for backup in list_backups(workspace_root, project):
                    size = disk_used(backup)
                    total += size
                    print(f"{project}  {backup.name}  {size / 1024 / 1024:.1f} MB")
    except WorkspaceBusy as busy:
        print(str(busy), file=sys.stderr)
        return 1
    if not projects:
        print("no backups")
    else:
        print(f"total {total / 1024 / 1024:.1f} MB")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="armor-updater --cli",
        description="Detects, installs, and manually updates the A.R.M.O.R. ecosystem's projects on this machine.",
    )
    parser.add_argument("--version", action="version", version=f"armor-updater {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    status_p = subparsers.add_parser("status", help="Show what's installed, its version, and the latest GitHub version of every project.")
    status_p.add_argument("--workspace", help="Workspace root to scan (default: this tool's own parent directory).")
    status_p.add_argument("--offline", action="store_true", help="Skip the GitHub check - local state only.")
    status_p.add_argument("--notes", action="store_true", help="Also print each project's real notes (family/parent, what's actually implemented, tech) below the table.")
    status_p.add_argument("--json", action="store_true", help="Machine-readable JSON instead of the human-readable table (ignores --notes).")
    status_p.set_defaults(func=cmd_status)

    install_p = subparsers.add_parser("install", help="Clone and build ONE project that isn't installed yet.")
    install_p.add_argument("project", help="Exact project name (see `status` for the full list).")
    install_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    install_p.add_argument("--no-build", action="store_true", help="Clone only - skip running the project's own build script.")
    install_p.add_argument("--check-tools", action="store_true", help="Before cloning, say which build tools the stack needs and which are missing here (advice only; nothing is blocked).")
    install_p.add_argument("--json", action="store_true", help="One JSON object on stdout (project, action, ok, error, results) and the human lines on stderr, for a script.")
    install_p.add_argument("--bundle", help="Install without Internet from this git bundle (made with `git bundle create file.bundle --all`); the signed release tag is checked as usual.")
    install_p.set_defaults(func=cmd_install)

    update_p = subparsers.add_parser("update", help="Pull and rebuild ONE project that's already installed.")
    update_p.add_argument("project", help="Exact project name (see `status` for the full list).")
    update_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    update_p.add_argument("--no-build", action="store_true", help="Pull only - skip running the project's own build script.")
    update_p.add_argument("--check-tools", action="store_true", help="Before pulling, say which build tools the stack needs and which are missing here (advice only; nothing is blocked).")
    update_p.add_argument("--json", action="store_true", help="One JSON object on stdout (project, action, ok, error, results) and the human lines on stderr, for a script.")
    update_p.add_argument("--bundle", help="Update without Internet from this git bundle; the signed release tag is checked as usual.")
    update_p.set_defaults(func=cmd_update)

    notify_p = subparsers.add_parser("notify", help="For a scheduled task: say which projects are outdated (and, with --ntfy-url, send it to a ntfy topic). Installs nothing; silent when all is up to date.")
    notify_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    notify_p.add_argument("--ntfy-url", help="A ntfy topic address (plain http(s), no credentials) to send the message to. Without it the message is only printed.")
    notify_p.set_defaults(func=cmd_notify)

    tools_p = subparsers.add_parser("tools", help="Say which build tools ONE project needs (Node.js, JDK, ESP-IDF, OpenSCAD...) and which are missing on this machine.")
    tools_p.add_argument("project", help="Exact project name.")
    tools_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    tools_p.set_defaults(func=cmd_tools)

    rollback_p = subparsers.add_parser("rollback", help="Put the newest backup of ONE project back in its place.")
    rollback_p.add_argument("project", help="Exact project name.")
    rollback_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    rollback_p.set_defaults(func=cmd_rollback)

    backups_p = subparsers.add_parser("backups", help="List the backups of replaced checkouts and the disk they take; --prune N keeps the newest N of each.")
    backups_p.add_argument("project", nargs="?", help="Only this project.")
    backups_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    backups_p.add_argument("--prune", type=int, metavar="N", help="Delete all but the newest N backups of each project.")
    backups_p.set_defaults(func=cmd_backups)

    android_p = subparsers.add_parser("android", help="Check the APK of the phone app against the hash its release publishes and, with --apply, install it over the previous version on a phone connected with adb. Without --apply it only says what it would do.")
    android_p.add_argument("--project", default="ARMOR-ANDROID-CONTROL", help="The project whose newest release holds the APK (default: ARMOR-ANDROID-CONTROL).")
    android_p.add_argument("--apk", help="An APK on disk instead of the newest release (then --sha256 or --sha256-file is required).")
    android_p.add_argument("--sha256", help="The hash the release publishes for that APK.")
    android_p.add_argument("--sha256-file", help="The published hash file of that APK.")
    android_p.add_argument("--cert-sha256", help="The certificate the APK must be signed with, instead of the one trusted for the project (needs apksigner of the Android build-tools).")
    android_p.add_argument("--allow-unpinned", action="store_true", help="Install although no certificate is trusted for the project: the signer is then not checked.")
    android_p.add_argument("--serial", help="The phone to install on (needed when more than one is connected).")
    android_p.add_argument("--adb", default="adb", help="The adb program (default: the one on the path).")
    android_p.add_argument("--apksigner", help="The apksigner program (default: the one on the path).")
    android_p.add_argument("--apply", action="store_true", help="Really install; without it nothing is changed.")
    android_p.set_defaults(func=cmd_android)

    return parser


#: The words that mean the command line even without --cli (a script or a cron job that runs `armor-updater status` must not open a window).
COMMAND_WORDS = {"status", "install", "update", "rollback", "backups", "tools", "notify", "android"}


def _print_whatever_the_console_holds() -> None:
    """A file or project name the code page of the console cannot hold is shown with a replacement mark; it must not end the command with an error."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


def main() -> int:
    _print_whatever_the_console_holds()
    arguments = [a for a in sys.argv[1:] if a != "--cli"]
    if "--cli" not in sys.argv and not (arguments and arguments[0] in COMMAND_WORDS):
        try:
            from .qt_gui import launch_qt_gui
        except ImportError:
            # A checkout can still run its original dependency-free desktop
            # shell before `pip install -e '.[gui]'` has been performed. This
            # is a compatibility bridge, not the preferred visual path.
            try:
                from .gui import launch_gui
            except ImportError:
                print("The Qt Quick GUI is not installed and tkinter is unavailable. "
                      "Use `--cli` on a headless system, or install the optional window with "
                      "`pip install -e '.[gui]'`.", file=sys.stderr)
                return 1   # nothing was done: a script must not read this as a success
            else:
                print("The Qt Quick GUI runtime is not installed; starting the legacy "
                      "Tkinter window. `pip install -e '.[gui]'` (build.bat does it on Windows) "
                      "installs the new one.", file=sys.stderr)
                return launch_gui(resolve_workspace_root())
        else:
            code = launch_qt_gui(resolve_workspace_root())
            if code != QML_NOT_LOADED:
                return code
            print("The Qt Quick window could not be loaded (PySide6 older than 6.10?); starting the Tkinter window.", file=sys.stderr)
            try:
                from .gui import launch_gui
            except ImportError:
                return 1
            return launch_gui(resolve_workspace_root())

    parser = build_parser()
    args = parser.parse_args(arguments)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except WorkspaceUnknown as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
