# ARMOR-UPDATER — CLI Reference

`armor-updater` with no arguments opens a windowed Qt Quick GUI. Passing `--cli` switches
to the headless argparse CLI documented here, before the optional desktop
runtime is imported, so `--cli` mode works on a genuinely headless CM5 with
no Qt/PySide6 desktop runtime installed and no display. A command word (`status`, `install`,
`update`, `rollback`, `backups`) as the first argument also runs the command line without `--cli`, so a script
or a scheduled job never opens a window; with no window available and no command, the program says so and
exits with 1.

Where the projects live: the parent folder of the updater's own checkout, or - when the updater is installed as
a package, where there is no such folder - the folder named by `--workspace`, by the environment variable
`ARMOR_WORKSPACE` or chosen before in the window; without any of them a command stops with exit code 2 and says so.

## tools and notify

- `armor-updater --cli tools PROJECT [--workspace D]`: which build tools the stack of the project needs and which are missing or too old here. The rules are in `data/toolchain_rules.json`. Exit 0 when all are there, 1 when one is missing or old, 2 for an unknown project. `install` and `update` take `--check-tools` to print the same lines (prefixed `Tools:`) before they start; nothing is blocked.
- `install PROJECT --json` and `update PROJECT --json`: for a script or the server. Stdout carries ONE JSON object `{"project","action","ok","error","results":[{"ok","message","code","params","unsigned","skipped"}]}` and the usual human lines go to stderr. `code` and `params` are the stable names a caller turns into a sentence; the exit code is the same as without `--json` (0 when every step worked, 1 otherwise).
- `armor-updater --cli notify [--workspace D] [--ntfy-url URL]`: for a scheduled task. It asks GitHub, prints which projects are outdated (nothing when none is) and, with `--ntfy-url`, sends the same text to that ntfy topic. It installs nothing. Exit 0 when it ran, 2 when GitHub did not answer for every installed project or the notice was refused.

## Usage

```
$ armor-updater --cli -h
usage: armor-updater --cli [-h] [--version]
                           {status,install,update,notify,tools,rollback,backups,android} ...
```

| Command | What it does |
| --- | --- |
| `status` | What is installed, its version and the version GitHub would give. |
| `install`, `update` | Clone or update ONE project, build it and put it in service. |
| `notify` | For a scheduled task: say which projects are outdated. |
| `tools` | Which build tools one project needs and which are missing here. |
| `rollback`, `backups` | Go back to the previous version; list or prune the previous copies. |
| `android` | Check the APK of the phone app and, with `--apply`, install it. |

`install`/`update` are deliberately separate from `status` and always
take one explicit project name: there is no "update everything" on the command line. A
fleet of real robots is not something to leave auto-updating
unattended: `status` shows what's outdated, a human picks what to
actually touch.

## What gets installed, and where the versions are kept

- **Channel.** By default (`release`) the newest tag `vX.Y.Z` whose signature verifies against the pinned keys is installed; a newer tag that does not verify is left out and named in the
  result, and with no acceptable tag nothing is installed. `{"update_channel": "development"}` (or `ARMOR_UPDATER_CHANNEL=development`) follows the tip of the default branch instead, under the
  signature policy below. See [SIGNED_TAGS.md](SIGNED_TAGS.md).
- **Layout.** By default the project folder is a link to a release folder under `<workspace>/.armor-updater/releases/<project>/`, and the previous releases stay there. In the `checkout`
  layout the previous checkouts are kept under `<workspace>/.armor-updater/backups/<project>/`.

## Commands

### `status [--workspace PATH] [--offline] [--notes]`

```
$ armor-updater --cli status -h
usage: armor-updater --cli status [-h] [--workspace WORKSPACE] [--offline]
                                      [--notes]

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root to scan (default: this tool's own
                        parent directory).
  --offline             Skip the GitHub check - local state only.
  --notes               Also print each project's real notes (family/parent,
                        what's actually implemented, tech) below the table.
```

Scans `--workspace` (or this tool's own parent directory by default) for
sibling folders that expose a valid `armor.project.json` — a folder
name alone is never enough to join the ecosystem — and, unless
`--offline`, checks each one's real published version on GitHub too.

```
$ armor-updater --cli status --workspace /path/to/workspace --offline
Workspace root: /path/to/workspace
(--offline: not checking GitHub - showing local state only)
PROJECT         MATURITY     ROLE      STACK       LOCAL     GITHUB    STATE
----------------------------------------------------------------------------
DEMO-PROJECT-A  functional   service   python      1.2.3     -         installed (not checked)

1/1 installed, 0 outdated (GitHub not checked)
```

If a project's manifest asks (`min_common`) for a newer version of `ARMOR-COMMON` than the installed one, `status` prints a warning on the error stream and, with `--json`, lists it under `common_notices`; nothing is held back. Set `ARMOR_UPDATER_MIN_COMMON=off` (or `min_common_check` in the settings file) to silence it. See `docs/UPDATER_CORE.md`.

### `install <PROJECT-NAME> [--workspace PATH] [--no-build]`

```
$ armor-updater --cli install -h
usage: armor-updater --cli install [-h] [--workspace WORKSPACE]
                                       [--no-build]
                                       project

positional arguments:
  project               Exact project name (see `status` for the full list).

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --no-build            Clone only - skip running the project's own build
                        script.
```

Clones the named project into a staging folder inside `--workspace`, runs its own `build-test.sh`/`.bat` there (unless `--no-build` is given) and only when the
build passes puts it in place (a project whose build fails is not left half installed). Every project's build runs `../ARMOR-COMMON/scripts/armor-project.sh`: a
project is not built when ARMOR-COMMON is not installed next to it, and a batch in the window goes ARMOR-COMMON first. A project name that
doesn't expose a valid manifest on GitHub is a real, reported failure —
never a silent no-op:

```
$ armor-updater --cli install NOT-A-REAL-PROJECT
Unknown ecosystem project: 'NOT-A-REAL-PROJECT'
The project must expose a valid armor.project.json on GitHub.
$ echo $?
1
```

### `update <PROJECT-NAME> [--workspace PATH] [--no-build] [--bundle FILE]`

Fetches the candidate, checks its signature, validates its own `armor.project.json` before the checkout is touched, refuses a version lower than the installed one, does nothing when the
candidate is the installed commit (or the checkout already holds it and has later commits), and otherwise builds it in a separate clone and puts it in service only when the build passed.
`--no-build` skips the build. Only one updater works on a workspace at a time (a lock under `.armor-updater/`); a second one is told to wait.

An update is refused, and nothing is changed, when:

- the checkout has local changes to tracked files, is on another branch, or its branch has diverged;
- it holds a stash, or commits of a local branch that were never pushed;
- a local file would be replaced by a file of the new version with other content;
- a release tag was moved on the origin after this computer fetched it;
- there is not enough free disk room: a copy of the project plus `min_free_mb` megabytes (a setting, 500 by default, 0 switches the check off).

Local data (files git does not track) follows the update, linked folders stay links, and published versions under `dist/<version>/` are copied too. A previous copy that holds packages the new
one does not have is marked and never deleted by the updater. `--ff-only` is deliberate: a healthy local checkout is never replaced.

(Exercised in `tests/test_install.py` and `tests/test_open_rows.py` with real git histories.)

A project whose manifest declares a port, a health path or a systemd unit is a service: the updater says so before the update, says afterwards that it has to be restarted, and whether it still
answers on this computer. It does not stop or start anything. `{"service_check": false}` (or `ARMOR_UPDATER_SERVICE_CHECK=0`) switches this off.

### Without Internet: `--bundle`

Make the bundle on a computer that has the repository, with `git bundle create PROJECT.bundle --all`, carry it over and run `armor-updater --cli install PROJECT --bundle PROJECT.bundle` (or `update`).
The signed release tag inside the bundle is checked as usual.

## Requirements

A manifest may carry the optional `requires` field, a list of project names that must be installed (and built) first. `install` and `update` refuse a project whose requirement is not
installed in the workspace and say which one is missing; the window does the same in its own language, and a batch puts every required project first (after ARMOR-COMMON, and a parent
before its children). A manifest without the field behaves as before.

## Signatures

On the `release` channel the signed release tag covers the release. On the `development` channel, by default (`warn`) an install or update goes ahead when the new revision carries no valid signature, and the output ends with a `WARNING:` line that says the revision is not signed;
`status` prints the policy in force. To refuse such a revision instead, choose `require`:

```json
{"signature_policy": "require", "allowed_signers_file": "/home/me/.config/armor/allowed_signers"}
```

in `~/.armor_updater_settings.json` (the older `"require_signed_commits": true` still means the same), or set `ARMOR_UPDATER_REQUIRE_SIGNED=1` for one run. With `require`, every new commit of
an update is checked before anything is built, and a refused candidate leaves the installed checkout untouched. A settings file that cannot be read is treated as `require`.

### The signers of the ecosystem

The updater ships the public key(s) that sign the commits of the ecosystem in `src/armor_updater/data/allowed_signers`, and pins their SHA256 fingerprints in `signature.py`. When no
`allowed_signers_file` is chosen, a signature is checked against that file, and only while the keys in it are exactly the pinned ones: a changed, added or missing key makes the check
fail (it never falls back to "trust anything"). A file chosen with `allowed_signers_file` replaces it on purpose. A test fails when the shipped file and the pin drift apart. The
default policy stays `warn`, so an unsigned revision is still installed with a warning until the commits are signed; `require` makes the ecosystem key mandatory.

### Only SSH signatures on commits (off by default)

`{"signature_formats": "ssh"}` (or `ARMOR_UPDATER_SIGNATURE_FORMATS=ssh`) makes the strict mode (`signature_policy: require`) refuse a commit whose signature is not an SSH one before it asks git to verify it: a GPG signature is accepted by git with any key of the local keyring, while an SSH one is checked against the allowed signers. The default, `any`, leaves the check as it was.

### Only signed tags (off by default)

`{"signed_tags_only": true, "allowed_signers_file": "...", "allowed_signers_sha256": "..."}` (or `ARMOR_UPDATER_SIGNED_TAGS_ONLY=1`) makes `install` and `update` accept only a revision that an
annotated git tag points at, with a signature that `git verify-tag` accepts against the allowed-signers file, which is used only while its SHA-256 equals `allowed_signers_sha256`. Without a tag,
with a lightweight tag, with a tag signed by another key or with a file that does not match the pin, nothing is installed and the reason is printed. The check runs before the manifest is read.
See [SIGNED_TAGS.md](SIGNED_TAGS.md) for the file format and how to sign a tag.

## Releases layout (the default)

A project is laid out as releases unless the person chooses otherwise: `{"deploy_layout": "checkout"}` in `~/.armor_updater_settings.json` (or `ARMOR_UPDATER_LAYOUT=checkout`) keeps
the older layout, in which the project is a plain checkout built in a staging folder and moved into place. Where the workspace cannot hold links (and nothing was chosen) the older
layout is used by itself. In the releases layout the project folder is a link (a symbolic link, a junction on Windows) to `<workspace>/.armor-updater/releases/<project>/<commit>/`. The candidate
is cloned and built in that final folder, so a virtual environment or an editable install is never made in one place and moved to another, and it is put in service by switching the
link. The previous release stays untouched; `rollback` (and the restore button) switch the link back; the newest three releases are kept, never the one in service.
A release whose build was not finished is never put back. A finished release in the way of a new build is moved to `<workspace>/.armor-updater/set-aside/<project>/`, where nothing is pruned.

**Migration.** The first update of a project that is a real checkout (ARMOR-UPDATER included) migrates it: a git bundle with its whole history is written to
`<workspace>/.armor-updater/layout-backups/<project>/` first (no backup, no move), then the checkout is moved to its own release folder and kept there, and the new release is linked
in (journalled; the next run undoes an interrupted move, and a link that cannot be made moves it back). When the folder cannot be moved because a program has files of it open (the
running updater on Windows), nothing changes and that update goes on in the older layout; the migration is tried again at the next one. The result says it (`layout_migrated`).

Risks and safeguards: the environment of a release that was left behind keeps the paths it was
built with, so after going back to it run its own `build.sh` once; on Windows the switch of the link is two operations and the next run finishes one a crash cut in two. any
update can be taken back with `rollback`.

**The check after the switch.** Right after the link is switched the updater looks at what the project's path leads to: that it is the new release, that its manifest can be read and has a
version, and that the commit checked out is the one that was built. If any of it is wrong the link goes back by itself to the release that was in service (or, for a project that had
none, is removed), the release that failed is deleted, and the result says why (`rolled_back`; `rollback_failed` if going back failed too, with the folder of the previous installation).
Nobody has to notice the problem and ask for a rollback. A project that is already a link, ARMOR-UPDATER included, is updated this way: the running program stays in its own release
folder, which is not touched by the switch.

## How a version is read

The version on GitHub is read from the manifest at the tip of the default branch without going through the cache of `raw.githubusercontent.com` (which can show the previous file for a few minutes
after a push): with a `GITHUB_TOKEN` through the contents API, otherwise from the commit that `git ls-remote` reports, and from the branch URL only when neither works.

## Exit codes

`status` exits `0` also when projects are outdated: that is information, not a failure. When GitHub did not answer for an installed project, `status --json` carries `"github_ok": false` and the
names in `github_unanswered`, and `notify` exits `2`. `install`/`update` exit `1` on any real failure (unknown project, refused candidate, failed clone, build or switch) and `0` on success.

## Network resilience

Every real GitHub request `status` makes (repository listing, manifest
fetch) retries up to 3 times with backoff for a genuinely transient
network failure (DNS/timeout/connection reset) before giving up — never
for a definitive HTTP response GitHub already returned (404/403/500). If
the remote catalog itself is unreachable or malformed, `status` falls
back to local-only state with a `WARNING:` line instead of crashing.

## GUI

The preferred desktop client is the Qt Quick/QML interface. It is supplied by
the optional `PySide6` extra and uses the same discovery and update services as
this CLI; see [QML Desktop GUI](QML_DESKTOP_GUI.md). `--cli` remains fully
stdlib-only for a headless CM5. A Tkinter window can still appear only as a
temporary compatibility fallback when the optional Qt runtime is absent.

Running `armor-updater` with no arguments opens the QML desktop client.
On Windows, `run-gui.vbs` is the console-free double-click launcher; bare
`run.bat` delegates to it. The client provides a filterable project table,
explicit Install/Update actions, real in-window checkpoints and a language
selector (8 languages; the CLI itself stays English-only, since it's
meant to be scripted/piped).

## An update that survives a crash

In the `checkout` layout, promoting an update takes two renames (the old checkout is moved aside into `.armor-updater/backups/<name>/`, then the new one takes its place). Both are written to a small journal in the
workspace before the first one happens, so a crash or a power cut between them is repaired the next time the tool runs: it finishes or undoes the promotion. An update is therefore correct
whether the process lives or not.

### `rollback <PROJECT-NAME> [--workspace PATH]`

Goes back to the previous version of the project: the previous release in the releases layout, the newest backup otherwise. What was in service is kept, so a rollback can itself be undone with another `rollback`.

### `backups [PROJECT-NAME] [--workspace PATH] [--prune N]`

Lists the backups (with the disk each takes). `--prune N` deletes all but the newest `N` of each project. Backups are never inside the scanned workspace folders, so they never show as projects.

### The evidence file

Every attempt appends one line to `<workspace>/.armor-updater/evidence.jsonl`: when it happened (UTC) and how long it took, the project, the version and commit before and after, whether it worked and why not.
