# =============================================================================
# ARMOR-UPDATER - QML Desktop GUI Guide
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================

# ARMOR-UPDATER QML desktop GUI

## Purpose

The desktop interface is a Qt Quick/QML control surface over the actual
ARMOR-UPDATER backend. It is not a static dashboard or a second update
implementation. Project discovery, GitHub checks and install/update operations
continue to use the same Python modules as `--cli`:

```text
QML Main.qml
    -> qt_gui.py / UpdaterBridge
        -> detect.py
        -> github_client.py
        -> install.py
```

This separation lets the presentation use animation, cards, colour states and
high-DPI graphics without duplicating any safety decision in QML.

## Runtime choices

- `--cli` remains stdlib-only and is the correct entry point on a headless CM5.
- The desktop mode uses the optional `PySide6` extra and starts automatically
  after `build.bat`; after `build.sh` install it with `pip install -e ".[gui]"`.
- On Windows, `run-gui.vbs` is the completely console-free desktop launcher:
  it starts the repository virtual environment's `pythonw.exe` directly.
  `run.bat` with no arguments delegates to it; `run.bat --cli ...` retains a
  visible terminal and `pause` deliberately for diagnostics.
- If the optional Qt runtime has not been installed yet, `main.py` temporarily
  starts the legacy Tkinter window instead. This fallback does not change
  command-line behaviour and can be removed only after the QML client has been
  proven on the intended CM5 desktop/VNC environment.

Install the visual runtime without an incremental version bump:

```bash
python -m pip install -e ".[gui]"
python -m armor_updater.main
```

`build.bat` installs `.[dev,gui]` and runs the project tests; `build.sh` installs only
`.[dev]`, for a machine without a desktop.

## Real interface flow

| Area | Real data / action |
| --- | --- |
| Local Ecosystem | Workspace selector plus discovered, installed and outdated project counts. |
| Project Registry | `armor.project.json` data, grouped parent-first by family and filtered by deployment target. |
| Safe Update | Selected project, manual Install or Update operation, optional no-build mode, real checkpoints, animated progress and a bounded live activity trail. |
| Safety Gates | Existing manifest discovery, single-project action and explicit confirmation; the QML layer cannot bypass them. |

The coloured status in the registry is derived from the same local-versus-GitHub
version comparison used by the CLI. A green row is current, amber indicates an
ahead local checkout, red indicates an available update, and muted rows are not
installed or could not be checked.

The action buttons follow that same state model instead of merely checking
whether a row is selected: a missing checkout enables only **Install**; a
locally current/ahead checkout enables neither action; and **Update** is
enabled only when GitHub exposes a strictly higher valid version. This prevents
an ambiguous reinstall or a no-op update from being presented as an available
operation.

## Operator-confirmed batch actions

The normal action panel also offers two explicit batch actions:

- **Install all missing** selects every discovered manifest that has no local
  checkout under the chosen workspace. It therefore fills a partial local
  ecosystem without reinstalling repositories already present.
- **Update all outdated** selects only installed projects whose valid GitHub
  version is strictly greater than the valid local version.

Each batch opens its own confirmation dialog. It remains a human-triggered
operation, never a timer or automatic background update. Projects run one at a
time through the same clone/fetch, manifest validation, anti-rollback and
non-versioning `build-test` logic as a single action. A failure is recorded in
the in-window evidence and later independent projects continue, providing a
complete operator report without falsely declaring the whole batch successful.
The checkpoint heading identifies the current project and its position in the
approved batch.

## Previous copies, requirements and signatures

The action panel also shows how many previous copies of the selected project the updater keeps (and the disk they take), with two buttons, each behind a confirmation dialog:
**Restore previous copy** puts the newest copy back (the version that was there is kept as a copy, so it can be undone) and **Delete previous copies** removes them.

A project whose `requires` list names a project that is not installed is refused with a sentence in the language of the window, and an install or update of a revision that carries no valid
signature goes ahead under the default `warn` policy, with a warning in the activity log and the status line; the policy in force is written to the log at every scan.

## Update profiles and signed tags

The **Profile** selector (beside the offline check) preselects the projects of a machine role: the CM5, an operator PC or a development PC. The roles are listed in
`ARMOR-DOCS/data/update-profiles.json` (a copy ships in `src/armor_updater/data/update-profiles.json`, used when the workspace has no ARMOR-DOCS checkout). With a profile chosen, a mark at
the start of each row shows whether the project is in it (click to include or exclude it), the batch buttons and their counts cover only the selected projects, and a line under the toolbar
says what the profile is for and warns about the projects it lists that are not discovered on this machine (they are skipped, never an error). The profile and the adjustments are remembered in
the settings file. The composition of the three roles is confirmed; a profiles file that carries `"proposal": true` makes that line say so.

The **Only signed tags** checkbox switches on the mode described in [SIGNED_TAGS.md](SIGNED_TAGS.md); it is off by default.

## Settings, busy window and services

The **Settings** button sets the update channel, the layout, the signature policy and the service check, each with a short explanation; a line says which environment variables win over what is
chosen there. While an operation runs the workspace cannot be changed and closing the window asks first. A project that declares a service is announced in the confirmation dialog. When the Qt
Quick window cannot be loaded (PySide6 older than 6.10), the Tk window opens instead.

## Real update evidence in the window

The update panel is not a cosmetic progress animation. An approved action
reports the actual sequence from `install.py` to the QML bridge:

1. **Preflight** validates the selected workspace and installed checkout.
2. **Source refresh** clones into a staging directory or fetches Git without
   changing the local checkout first.
3. **Manifest validation** checks the fetched candidate, including the
   anti-rollback rule, before a fast-forward-only merge can be applied.
4. **Build-test** runs that repository's own non-versioning build script, or
   is explicitly marked skipped when the operator selected source-only mode.
5. **Complete** is reached only after all approved steps succeed.

When launched graphically, Git and the selected `build-test` process have
their output captured without creating a second Windows command window. The
panel shows the last useful lines as bounded evidence; it never claims that an
install/update succeeded merely because the animation reached the end. A
failure marks the active checkpoint red and leaves the project untouched past
the failed safety gate.

The **About** button records the running updater version, licence, author and
Qt Quick runtime, and opens this repository on GitHub.

When an action begins, its checkpoint panel replaces the selected-project
card and action buttons in the same visual slot. Safety Gates and Activity Log
therefore retain their usable lower-panel space. The evidence remains after an
action completes; selecting another project restores the normal selected
project controls. The header uses `src/armor_updater/assets/ARMOR_ICON.svg` at the original
54 px badge size rather than a text-only placeholder. It is rendered by Qt
Quick `VectorImage`, with its supported SVG transform animation explicitly
looped, so the official animated mark remains alive in the desktop surface.

For the operating-system window and Windows taskbar, `qt_gui.py` uses the
native `src/armor_updater/assets/ARMOR_ICON.ico`. It is generated from that same SVG by
`tools/generate_app_icon.py`, so the source identity is never duplicated by
hand. Run it after intentionally changing the SVG asset.

## Visual design system

`qml/Main.qml` is intentionally a native QML scene rather than a themed
widget layout. It uses a deep navy background, cyan identity accents, status
colours, card elevation, hover transitions and an animated busy indicator. The
public real-interface captures are:

```text
images/screenshots/projects.png          # overview and project states
images/screenshots/project-selected.png  # a selected project
```

They document a real local session. Values shown by the application always
come from the live bridge, not from either image or from hard-coded sample
rows.

## QML validation

With the GUI extra installed, Qt's own linter is available:

```bash
pyside6-qmllint src/armor_updater/qml/Main.qml
```

The regular CI intentionally does not install the large desktop runtime just to
validate the command-line updater. Source compilation and the existing test
suite still run in CI; local GUI work additionally uses the QML linter and a
headless Qt smoke load.
