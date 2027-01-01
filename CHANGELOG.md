# Changelog

All notable changes to this project are documented here.

## [Unreleased]

### Added

- `install --bundle` and `update --bundle`: install or update without Internet from a `git bundle`; the signed release tag is checked as usual.
- A Settings button in the window for the update channel, the layout, the signature policy and the service check, in eight languages.
- A project whose manifest declares a service is announced before the update, the result says that the service has to be restarted, and whether it still answers on this computer (`service_check`, on by default).
- The test suite also runs on Windows.

### Fixed

- The release channel accepts the signed release tag under a strict signature policy, and names the newer tags it left out and why.
- `status` and the window compare with the newest release tag, which is what would be installed, and a tag withdrawn at the origin is not offered any more.
- A moved release tag is named as such, and a checkout that already holds the release and has later commits is left alone.
- An update is refused when the checkout holds a stash or local commits that were never pushed, or when a local file would be replaced by one the new version brings.
- Linked data folders stay links, published versions under `dist` follow the update, and a previous copy that holds packages found nowhere else is never deleted.
- An update does not start without free disk room (`min_free_mb`), and what an interrupted run left behind is removed.
- The workspace lock is also a lock of the operating system: two updaters cannot both take over a leftover, and a reused process number does not keep it.
- The window lists every project at start, keeps its workspace while it works and asks before closing; the updater is installed last in a batch.
- Deployment categories: phones and watches are mobile, the CM5 is a server.
- `status --json` stays one JSON object whatever git and the build write; `status` and `notify` say when GitHub did not answer.
- Windows: a workspace with `&` in its name works; build scripts are run by name in their own folder.
- When the Qt Quick window cannot be loaded, the Tk window opens. The Qt extra asks for PySide6 6.10 or newer.
- README: the test count is the 1039 the runner collects.
- The documents describe the release channel, the releases layout and where previous versions are kept.

### Changed

- The test counts and figures of the README match what runs now.
- The window and the messages call the target board CM5 / Jetson.
- The READMEs say what the program does today and give the current count of tests, in the eight languages.

## [0.3.1] - Safer rollback and release switching

### Fixed

- **`backups` and `rollback` take a project name only:** a path such as `..` is refused, so pruning can no longer delete the releases or anything outside the folder of one project.
- **Going back never returns to a release already given up:** a release left behind by `rollback` is marked and listed last.
- **A switch that fails half way leaves the project as it was,** and a link waiting for a folder that is gone is not put in place.
- **A backup that could not be deleted is not counted as deleted,** and a half-deleted one is never restored.
- **Only SSH-signed release tags are verified;** a tag signed any other way is refused.
- **The build scripts find ARMOR-COMMON:** a project built in its staging or release folder is told where the workspace keeps ARMOR-COMMON (`ARMOR_COMMON_DIR`, unless it is already set).
- **`rollback` works with releases:** the command line now goes back to the previous release, as the restore button does, or to the newest backup.
- **Updating after going back never deletes a finished release:** the newer release is set aside under `.armor-updater/set-aside/`.
- **Data saved while the new version was being built is kept:** local files changed during the build are copied again just before the switch.
- **A half-made release is never put in service:** a release being built is marked until it is finished, and going back skips it.
- **An updater that updated itself keeps its workspace:** running from a release folder it still looks for the projects in the workspace.
- **Tried on the bench:** the updater has been used; the README and the manifest say so.
- **The pictures of the window are taken again:** they showed earlier versions of the projects; they are drawn by the capture tool of the repository over a made-up workspace.

## [0.3.0] - Stricter version parsing, safer notify command and many more tests

### Fixed

- **The `min_common` reader only accepts ASCII digits:** the shared `common_gate.py` matched versions with `\d`, which also takes Arabic-Indic and fullwidth digits, so a `min_common` written with them was read as a version. It now uses `[0-9]` and ends with `\Z`; the same change is in every copy of the file and the digest in the tests is updated. Test in `tests/test_common_gate.py`.

### Changed

- The READMEs, the repository structure figures and the Project status state the current number of tests (1020).
- **The workflow that fetches the other repositories tries a failed clone again:** up to three attempts with a short wait, so a network hiccup no longer turns the run red.
- The READMEs and the repository structure picture state the current number of tests (980).

### Fixed

- A version with a sign, spaces, underscores or digits of another script (`-1.2.3`, `1_0.2.3`) is no longer read as a number by the version parser, and the manifest version pattern now accepts only the digits 0 to 9.
- The `notify` command no longer stops with an error when the status it reads is valid JSON but not an object (`null`, a list, a text) or when its list of projects is empty of objects or missing a name: it says the status could not be read, or leaves out what it cannot list.

### Tests

- The limit of the list of the notice (20 and 21 projects), the missing names and versions, the states that are not listed, and a connection that cannot be made.
- The corners of the version parsing: patterns that match only in part, the build field below and from 0.8.0, ordering and sorting, equal versions, empty or non-numeric parts, and the texts the manifest pattern must refuse.

## [0.2.9] - The phone app only from a trusted signer

### Security

- **The phone app is installed only when its signer is trusted:** `android --apply` now needs the certificate of the project (the file of trusted signers, or `--cert-sha256`); the certificate of the published ARMOR app is included, and `--allow-unpinned` is the explicit way to install without that check.
- Downloads of the APK and of its release accept only https addresses of GitHub, redirects included, and the file is saved under a fixed name.

### Changed

- The name and e-mail of the author are now in the file headers and at the start of the README.

- The test of a hanging step no longer fails when the ended process disappears while it is being read.

## [0.2.8] - Workflows without scheduled triggers

- Figures of the structure record refreshed.

- **No workflow runs on a timer any more:** the scheduled triggers (and the notice sent to the central dashboard, where there was one) are removed, so GitHub Actions only works on the software of this repository when it changes or when a person starts it.

## [0.2.7] - Safer updates and more checks

- **A step that hangs no longer blocks the updater:** a git command is ended after 10 minutes and a build after 60, with everything it started (`git_timeout_s` and `build_timeout_s` in the settings; 0 means no limit).
- **A long wait asked by GitHub is not slept through:** past two minutes the call fails and says when to try again.
- **An update stops when the local data cannot be listed**, instead of installing the new copy without the settings, users and certificates.
- The CI fetches the sibling repositories from the server and the owner it runs on, so it also works on a copy of the ecosystem hosted somewhere else.
- **A rate-limit reset time that is absurdly large no longer raises:** the sentence about the hourly limit of GitHub now falls back to the plain status code when the reset header is out of range for the platform, instead of ending the lookup of that project with an overflow error.
- **Tests for the corners the coverage report left open:** the releases layout when links, junctions, backups or the check after a switch fail; every refusal and failure of an install, an update and an update as a release, with git and the build replaced by a script; the Tk window without a screen (rows, selection, buttons, the queue of results, the scan); every way a manifest or a profiles file can be wrong; the lookup of GitHub when the network, the limit or a manifest misbehaves; and the shared-contracts notices.
- **Tests for the registry tool when ssh-keygen or the files fail:** a manifest that cannot be read, a tag git does not find, a key whose public half cannot be had, a signing that fails or writes no file, a signature that does not verify (it is removed), a registry that passes the signature but cannot be read, and the command line without a key. They use a stand-in for ssh-keygen, so they need none on the machine. No behaviour changes.

## [0.2.6] - Healing of an update cut at the worst moment, solar touch screen in the Complete role

- **An update cut at the worst moment is healed:** a crash right after the installed folder was moved aside (before that step was written down) now brings it back, and a crash right after the project was linked to its new release no longer removes that release.
- **The solar touch screen is part of the Complete role:** the shipped profiles list ARMOR-NODE-SOLAR-HMI in that profile only; the other profiles are unchanged.
- **The shared tools read the output of processes as UTF-8:** `tools/status_lights.py`, `tools/sync_manifests.py` and `tools/universal_readme_check.py` are the current copies; on Windows a character outside the code page no longer breaks a check.

## [0.2.5] - Cut downloads, damaged files and local names outside ASCII handled, machine roles confirmed

- **A download cut in the middle is asked again or reported instead of ending in an error:** the lists and manifests read from GitHub are retried and then explained, so the window is not left busy; an APK that arrives short is reported as cut, and a notice that cannot be sent (no network, a cut connection) ends the `notify` command with a message and exit code 2.
- **Damaged files, or files saved in another encoding, no longer stop the updater:** a settings file in another encoding is left as it is and keeps the protections on, a byte-order mark is accepted, one unreadable manifest or profiles file is reported or replaced by the shipped one, and one cut line of the evidence log hides neither the others nor the next one.
- **Output outside the code page of the console is not an error:** what git, `adb` and the build tools write is read without failing on a character that cannot be decoded, and a name the console cannot show is printed with a replacement mark.
- **Local files with names outside ASCII are no longer left behind by an update on Windows:** the names git reports were read with the code page of the console, so a file such as `configuración.json` or one with a Japanese name was not found and the updated installation was missing it, and a changed file of that kind was named wrongly. What git writes is now read as UTF-8, which also lets a manifest or a commit message with such characters through.
- **The shared project tool is the current one:** the copy follows the shared repository, which now knows the new solar panel node.
- **The machine roles are confirmed:** the profiles shipped with the updater (CM5, operator PC, development PC) no longer say that their composition is a proposal, so the window stops showing that note. The components are the same; a profiles file with `"proposal": true` still shows it.
- **The copy of the shared validator is current:** `tools/armor_ci_validate.py` now also checks with `node --check` that the scripts served to a browser parse, in a repository that has them under `panel/` or `public/`.

## [0.2.4] - SSH-only commit signatures, stricter signer and tag checks and generated file trees

- **The structure generator can write a figure read from the code:** `tools/make_structure.py` resolves `{{fact:NAME|LAST}}` in the descriptions of `docs/structure.json` where the documentation tools are next to the repository, and writes LAST (the figure it had when last written) everywhere else, so a repository still builds on its own.
- **The test counts of the repository structure are read from the code:** the tests, test modules, JSON Schemas and conformance payloads that `docs/structure.json` states are `{{fact:...}}` markers now, so the tree and the picture follow the tests instead of a number typed by hand.
- **The Security and Updates lights of the Project status table follow the evidence ceiling:** they cannot be above what the Hardware row may show for the evidence of the manifest, and Security is never green; the rows that were higher are now orange in the eight READMEs, and `tools/status_lights.py` is the new shared copy.
- **The file tree of the README is drawn from the structure source:** the text tree in the eight READMEs is generated from `docs/structure.json`, the file that also draws the picture, so the two cannot disagree; it states the current count of 454 tests in 39 modules.
- **The Architecture picture rounds its coordinates to two decimals:** the legend positions no longer carry floating-point noise such as 399.9999999999999, so `make_architecture.py --check` gives the same answer on every machine; the shared tool is the one of ARMOR-COMMON.
- **The shared tools of the manifest and the status lights gain an opt-in strict check of the evidence:** `sync_manifests.py` and `status_lights.py` take `--strict-evidence` (off by default; `ARMOR_STRICT_EVIDENCE=1` switches it on for `armor_ci_validate.py`).
- **The strict mode can accept only SSH signatures on commits:** `signature_formats` in the settings (or `ARMOR_UPDATER_SIGNATURE_FORMATS`) set to `ssh` refuses a commit that carries a GPG signature, which git would otherwise accept with any key of the local keyring; the SSH ones are still checked against the allowed signers. The default, `any`, changes nothing. Tests with a commit that carries a GPG header, one without a signature and, where `ssh-keygen` exists, a really signed one.
- **The signers file used to check the registry limits every key type to the registry namespace:** the option is now put before the key whatever its type (`ssh-`, `ecdsa-`, `sk-`), not only before an `ssh-` one, and a line with no key makes the check fail with a reason instead of being passed on untouched. The file shipped today holds an `ssh-` key, so its result does not change. Tests for each type of key, with and without an option already on the line.
- **A release tag must carry its own name:** the name written inside the signed tag object has to match the name of the reference, both when the newest signed release is chosen and in the signed-tags check; a reference such as `v9.9.9` pointing at the signed object of an older release is skipped with the reason shown, so a fresh install can no longer be steered to an old release. Tests with scripted answers.

## [0.2.3] - A signed registry of releases, the newest signed release by default, the confirmed profile tiers and the layout corners tested

- **A tool to make, sign and check the signed registry of releases:** `python -m armor_updater.registry_tool` has `build` (the commit under the tag of each repository, leaving out and naming the versions that have no tag), `sign` (the key is the PATH in `ARMOR_RELEASE_SIGNING_KEY` or `--key`; the tool never reads, prints or copies it, refuses a key that is not one of the pinned ones and checks the signature it made), `verify` (for anyone: `REGISTRY=PASS` with what the registry lists) and `keys`. `docs/RELEASE_REGISTRY.md` says what is signed, where it is published and the commands to choose the key; the tests use a key made for each test.
- **A signed registry of releases can be required before a release is installed:** `releases.json` (project, version, commit, and for firmware the board and file hash) with a detached SSH signature in the namespace `armor-releases`, verified against the pinned keys of the ecosystem; the settings `release_registry_required` and `release_registry_file` (or the two environment variables) switch it on, it is off by default and fails closed when on; tests with a real key where `ssh-keygen` exists.
- **The updater installs the newest signed release by default:** an install or an update takes the newest tag `vX.Y.Z` that is annotated and verifies against the pinned keys of the ecosystem, and never the tip of the branch; a newer lightweight tag or a tag signed by another key is skipped, and when no tag qualifies nothing is installed and the reason is shown (the fresh install leaves nothing behind). The list of trusted signers is the file versioned inside the updater, trusted only while it holds exactly the pinned fingerprints, so changing it needs a signed release of the updater. `update_channel: development` (or `ARMOR_UPDATER_CHANNEL=development`) follows the branch as before and is an option, not the default; anything else, a damaged settings file included, is the release channel. Tests with doubles and end to end with real keys.
- **The three tiers of the update profiles are the ones the owner confirmed:** Minimal (the server, the shared contracts and Studio), Standard (Minimal plus the five field nodes, the Android and iPhone apps and the vision service) and Complete (Standard plus voice, AI, the simulator, the hardware models, the network watcher and the DevOps tools). The titles and descriptions are in the eight languages, the profiles can still be adjusted and the adjustment is remembered, and the note about a proposal now covers only the CM5, operator PC and development PC roles. The copy in the documentation repository is the same file.
- **The corners of the releases layout are tried in a throwaway folder:** who is asked to use the layout (the checkout layout, an unknown choice, a workspace that cannot hold links, a person who chose releases), where a release lives, the list of releases newest first with a stray file ignored, what is pruned (the newest kept, the one in service never deleted and counted as kept, nothing when there are few), and the ways the backup of a history fails or succeeds. Sixteen tests.

## [0.2.2] - Tests for the model of the desktop window: `tests/test_qt_bridge.py` tries the model the window reads (its properties, the list of projects with the state of each, the filters, the update profiles, the language, the selection, the refresh

- **Tests for the model of the desktop window:** `tests/test_qt_bridge.py` tries the model the window reads (its properties, the list of projects with the state of each, the filters, the update profiles, the language, the selection, the refresh, install, update, the batch, restore and clean, and the steps of an operation) with the network and the installer replaced by stand-ins and nothing read from or written to the home folder. The workflow `coverage-floor.yml` now installs Qt and a virtual display, so the windows count: lines 88.2, branches 82.2 (measured 88.74 and 82.75; before: 67.2 and 71.0).

- **A floor for the test coverage:** the workflow `coverage-floor.yml` runs the Python tests under coverage and fails when the lines or the branches fall below `docs/coverage_threshold.json`. Floor of src/armor_updater: lines 66.8, branches 70.5 (measured 67.20 and 70.98; the Qt window and the Tk window are not run by the tests). Raising it is a change of that file, made with a figure measured by the workflow.

- **Tests for the promotion that goes wrong and for the environment that is made again:** a checkout that cannot be moved aside stays as it was, a candidate that cannot be put in place leaves the old one back and the candidate for inspection, a restore that also fails names the folder that holds the previous installation, and the build script that makes the environment again is run in the right folder with its output kept only when a window shows progress.

- **`armor-updater android` installs the phone app from its release:** it takes the APK of the newest release of ARMOR-ANDROID-CONTROL (or one given with `--apk`), refuses it unless its SHA-256 is the one the release publishes next to it (an APK without a published hash is never installed), optionally refuses it unless it is signed with the certificate pinned with `--cert-sha256` (read with `apksigner`; a pin without `apksigner` is a refusal, not a skip), and with `--apply` runs `adb install -r` on the one authorised phone (`--serial` when several are connected; a phone that is unauthorised or offline is never guessed past). Without `--apply` it only says what it would do. Tests cover the hash, the pin, the choice of the phone and the failures of `adb`, with `adb`, `apksigner` and the network replaced.

- **Three more update profiles for the CM5, in the shared profiles file:** "CM5, minimal" (the server, Studio and the shared contracts), "CM5, standard" (plus the updater, the DevOps tools, vision and the network layer) and "CM5, complete" (everything that can be deployed there, with the AI and voice services). Their texts are in the eight languages and their components are data in the profiles file, not code; the existing profiles are unchanged.

## [0.2.1] - A release publishes the allowed-signers file with its SHA-256 and its fingerprints: tools/publishallowedsigners.py makes allowedsigners, allowedsigners.sha256 and allowedsigners.fingerprints from the shipped file and refuses... (and 2 more changes)

- **A release publishes the allowed-signers file with its SHA-256 and its fingerprints:** `tools/publish_allowed_signers.py` makes `allowed_signers`, `allowed_signers.sha256` and `allowed_signers.fingerprints` from the shipped file and refuses while that file does not hold exactly the pinned keys; `--check` verifies a published set; the workflow `release-signers.yml` runs both when a release is published and uploads the three files next to the other assets, so the file can be pinned by its hash (`allowed_signers_sha256`). Five tests in `tests/test_publish_allowed_signers.py`.
- **`status` warns when a project asks for newer shared contracts than the installed ones:** the `min_common` of a project is compared with the installed version of `ARMOR-COMMON` and a warning is printed on the error stream (and listed under `common_notices` in the `--json` output). It only warns: no update is held back. The switch is `min_common_check` in `~/.armor_updater_settings.json` or `ARMOR_UPDATER_MIN_COMMON` (`warn`, the default, or `off`). The reading lives in `common_gate.py`, the same file in every updater, pinned by a digest in the tests.
- **The updaters are tested against one contract of manifest fields:** the same test in every updater pins the required and optional fields and the attributes of the reader's result, and compares them with the readers of the other updaters when they sit next to this repository. The contract is written down in `docs/UPDATER_CORE.md`.

## [0.2.0] - The manifest may carry the optional mincommon: the oldest version of the shared contracts a project works with is accepted and read (ProjectManifest.mincommon); a value that is not a version is ignored and never refuses the... (and 2 more changes)

- **The manifest may carry the optional `min_common`:** the oldest version of the shared contracts a project works with is accepted and read (`ProjectManifest.min_common`); a value that is not a version is ignored and never refuses the manifest, and nothing is decided by it yet. A misspelled name of the field is still refused. The publication of the field by the projects is described in `docs/UPDATER_CORE.md` as the second phase.
- **The names of the family come from a profile:** the GitHub client, the settings, the evidence file, the installer, the signature policy and the window take the user agent, the environment variables, the hidden file names, the state folder and the manifest file from the profile of `updater_core.py`, with the values this updater has always used (`docs/UPDATER_CORE.md`). The worker threads of the GitHub client are named after this family.
- **The profile class is one file shared by the updaters of the families:** `EcosystemProfile` lives in `updater_profile.py`, which is the same file in the HYDRA-UMC, URTC and A.R.M.O.R. updaters; `tests/test_updater_profile_copy.py` pins its digest and compares the copies next to this repository, so a copy edited in one place only fails the tests.

## [0.1.9] - The launchers find the shared repository through ARMORCOMMONDIR: build, build-test, test and run (.sh and .bat) use the folder named by that variable when it is set and the sibling ARMOR-COMMON folder otherwise, so a checkout... (and 5 more changes)

- **The launchers find the shared repository through `ARMOR_COMMON_DIR`:** `build`, `build-test`, `test` and `run` (`.sh` and `.bat`) use the folder named by that variable when it is set and the sibling `ARMOR-COMMON` folder otherwise, so a checkout with another layout builds without changing a file.
- **One licence name in every file:** the headers, the launchers, the tests, the about text of the eight languages and the dispatch workflow comment all say GPL-3.0-or-later, as the licence of the project does.
- **An "only signed tags" mode, off by default:** with `signed_tags_only` in the settings (or the checkbox in the window) `install` and `update` accept only a revision that an annotated git tag points at and whose signature `git verify-tag` accepts against an allowed-signers file pinned by its SHA-256 (`allowed_signers_sha256`). No tag, a lightweight tag, a tag signed by another key or a file that does not match the pin means nothing is installed, with the reason, and the check runs before the manifest is read. `docs/SIGNED_TAGS.md` gives the format, `docs/allowed_signers.example` an example without a real key and the steps to sign a tag.
- **Update profiles by machine role:** a Profile selector in the window preselects the projects of the CM5, an operator PC or a development PC (the roles are data in `ARMOR-DOCS/data/update-profiles.json`, with a copy in the package), lets the person adjust them with a mark on each row, limits the batch buttons to them, warns about the listed projects that are not discovered and remembers the choice in the settings. The composition of the roles is a proposal to be confirmed. Tests: 386 (before 360).
- **`install` and `update` can answer in JSON:** with `--json` stdout carries one object (project, action, ok, error and each step with its stable code and values) and the human lines go to stderr, so a script or the server can read the result without parsing text. Without the flag nothing changes. Tests: 360 (before 358).
- **The README shows screenshots of the updater window:** two pictures with a sentence under each (the project registry and the safe update of one project), in the eight languages, drawn off screen over a made-up workspace by `tools/capture_screenshots.py` and listed in `docs/screenshots.json`.

## [0.1.8] - A check of the build tools a project needs and a notice that updates exist for a scheduled task

- **A check of the build tools a project needs:** the new command `tools PROJECT` says which tools the stack of a project needs (Node.js 22 or newer, a JDK 17 or newer, the Android SDK, ESP-IDF, OpenSCAD, Rust, Docker) and which are missing or too old on this machine; `install` and `update` take `--check-tools` to say it before they start. The rules are data (`data/toolchain_rules.json`), the programs are run with a fixed argument list and a short time limit, never through a shell, and it is advice only: nothing is blocked. The exit code is 1 when one tool is missing.
- **A notice that updates exist, for a scheduled task:** the new command `notify` says which projects are outdated and, with `--ntfy-url`, sends the same text to a ntfy topic (a plain http or https address without credentials). It installs nothing, prints nothing when all is up to date and exits with 2 when GitHub could not be asked or the notice was refused.
- Tests: 358 (before 327).

## [0.1.7] - Sources that pass the type checker, translated words left in English and the type check in the documentation

- **The sources pass the type checker:** both windows and the install and git helpers are annotated so `mypy==2.4.0` reports nothing (with PySide6 installed), the test scripts run it after the linter, and tests fix the state the windows keep.
- **Words left in English are translated:** the workspace, build and build test labels now read in Spanish, French, Italian, German and Portuguese (Portugal).
- **The documentation covers the type check:** the README (eight languages) says the test scripts run the linter and `python -m mypy` before the tests, and counts 321 tests in 28 modules.

## [0.1.6] - The lights of Project status follow the evidence of the manifest, the universal README in the eight languages and the pictures from shared tools

- **The lights of Project status follow the evidence of the manifest:** the manifest says how far the repository has been shown to work (`evidence`: `host-test`, `simulator`, `bench` or `field`) and the validator fails when a light is above what that evidence and the maturity allow (`tools/status_lights.py`), so a green that never ran on real hardware cannot come back.
- **The README follows the universal layout in the eight languages:** a threat and defence table with the real limits, every command with its options (including `backups --prune`, `--offline`, `--notes`, `--json` and `--no-build`), the settings, the tests by area, troubleshooting, the Architecture picture drawn from `docs/architecture.json` and the Repository Structure drawn from `docs/structure.json`.
- **The layout of the README is checked in the CI:** the validator runs the shared `tools/universal_readme_check.py` and fails when the README differs from the universal layout.
- **The pictures of the README come from shared tools:** `tools/make_architecture.py` draws `images/architecture.svg` from `docs/architecture.json` and `tools/make_structure.py` draws the Repository Structure (the text tree and the animated picture) from `docs/structure.json`; both measure every text, and `--check` fails when a picture, its description or the code it points to disagree. They are vendored from ARMOR-COMMON like the shared CI checks.

## [0.1.5] - The updater and the registry of the family are held together by tests and the releases layout is the default

- **The updater and the registry of the family are held together by tests:** every repository that the registry of ARMOR-COMMON names has to publish a manifest this updater accepts, with the name and the group the registry gives it, and what a manifest requires to be installed first has to be a repository of the family (`tests/test_family_registry.py`).
- **The releases layout is the default:** every project, ARMOR-UPDATER included, is a link to `releases/<commit>`. The first update of an existing checkout migrates it by itself: a git bundle of its whole history is written first, the checkout is kept as a release, and if anything fails the link goes back (or, where the folder cannot be moved or the workspace cannot hold links, that update goes on in the older layout with nothing lost). `deploy_layout: checkout` keeps the older layout. Said in the eight languages (`layout_migrated`), with tests for the migration, the backup and the fallback.

- **A release that fails its check goes back by itself:** right after the link of the releases layout is switched, the updater checks that the path leads to the new release, that its manifest can be read and that the commit is the one built; if not, the link returns to the release that was in service (a new project is left without a link), the failed release is deleted and the window and the command say why, in the eight languages (`rolled_back`, `rollback_failed`).
- **The window no longer fills the console with `Cannot read property ... of null` when it closes:** the windows are deleted before the object their bindings read, instead of the other way round.

- **The build scripts work when the python first on the PATH makes a venv with no activate script** (for example the python that ESP-IDF installs): the venv is made with the `py` launcher when there is one and its own python, or its folder first on the PATH, is used instead of the activate script.

- **Signers of the ecosystem:** the public keys that sign the ecosystem's commits ship with the updater and their fingerprints are pinned in the code; without a file of the person's own, signatures are checked against them, and a changed, added or missing key fails closed. A test fails when the file and the pin differ.
- **Releases layout (optional):** `deploy_layout: releases` builds each candidate in its final folder and puts it in service by switching a link, keeping the previous releases so that going back is one more switch. Off by default, never applied to the updater itself, with a journalled first migration, tests for the build failure, the migration, the rollback and the pruning, and the risks written in the CLI reference.
- The repository has a security policy, a code of conduct, a contributing guide and a support file.
- The banner follows the animated style of the ecosystem banners, with the name, the kind and the technologies of the project.
- **No more console windows:** every git call the graphical updater makes (version reads, the remote check, signatures, the dirty check of a project, the manifest of a revision) now starts without a console of its own. Started from the silent launcher (pythonw.exe has no console) each one used to open a command window, and a screen that checks many projects filled the desktop with them. A test fails if any child process of the updater is started without the flag.

## [0.1.4] - Requirements between projects, signatures that warn by default, fresh version reads and buttons for the previous copies

- **Requirements:** a manifest can name the projects that must be installed first with the optional requires field. A batch puts them first (after ARMOR-COMMON, and a parent before its children), and an install or update of a project whose requirement is not installed is refused with a clear message, said in the eight languages of the window; a manifest without the field behaves as before.
- **Signatures warn by default:** a revision without a valid signature is installed or updated all the same, and the window and the command line state that it is not signed. Choosing require in the settings (signature_policy) refuses it as before, with every new commit checked, and a settings file that cannot be read still counts as require.
- **Fresh versions:** the version on GitHub is read without the stale cache of raw.githubusercontent.com, through the contents API when there is a token and at the exact commit that git ls-remote reports when there is not; the branch URL is only the fallback.
- **Previous copies in the window:** both windows (Qt Quick and Tk) have a button to restore the previous copy of the selected project and one to delete the kept copies, each asking first, and show how many copies there are and the disk they take. status shows the same and the signature policy in force.
- Every new text of the window exists in the eight languages; refusals and unsigned installs carry a code so the window says them in its own language, while the command line stays in English.
- The install code is split by responsibility (git_ops, staging, promotion and the decisions in install), the lint check ruff runs in build-test, and a test installs a project end to end whose build makes a virtual environment in the final place.
- Tests: 191 (before 140).

## [0.1.3] - Default-branch awareness

- An update is refused when the checkout is on a branch other than the repository default branch, instead of merging the default branch into it.
- Discovery records each repository default branch, and the fallback manifest lookup uses it instead of assuming main.
- run.sh and the CLI header describe the GUI requirements and the ordered batches of the window.
- The changelog now says the signature check applies when the signature policy is switched on.

## [0.1.2] - Updates that survive a crash, a project that cannot be left half installed and commands that mean what the README says

- **A promotion is journalled.** The two renames that put a new checkout in place of the old one are recorded on disk first; if the process dies between them (a kill, a power cut) the next run puts the previous checkout back instead of leaving the project without a folder. The journal the earlier code looked for lived in a package that never existed, so the recovery never ran; it is now part of the updater.
- **Backups out of the way:** the replaced checkout is kept under `<workspace>/.armor-updater/backups/<project>/` (the newest three), not next to the projects, where each one showed as a project with an invalid manifest and took the disk of a whole checkout for ever. `rollback <project>` puts the newest back (and can itself be undone), `backups` lists them with their size and `--prune N` trims them.
- **An update to the commit already installed does nothing** (before, it cloned, built and promoted again, making another copy).
- **A new project is built before it takes its place:** a failed build installs nothing, instead of leaving a folder that said *already exists, use update*.
- **Virtual environments survive the move:** the environment the build made in the staging folder holds its absolute path and broke when the folder was renamed; it is now removed before the promotion and made again in the final place by the project's own `build.sh`/`.bat`.
- **One updater at a time:** a lock under `.armor-updater/` stops a window and a command, or two windows, from working on one workspace together (one left by a process that is gone is taken over).
- **The window cannot be left busy for ever:** whatever fails inside an install or update (git missing, a file in the folder open, a full disk) comes back as a failed result with its line of evidence, where before it killed the worker and left every button disabled.
- **A batch goes ARMOR-COMMON first,** a parent before its children, and a project is not built when ARMOR-COMMON is not installed next to it (every build needs it); a batch used to go alphabetically and fail the first projects.
- **Local data is carried over right:** a build folder at any depth (`app/build`, `.gradle`, a nested `node_modules`) is no longer copied into the candidate, which made updates slow and the verified build reuse old artifacts.
- **Commands:** `armor-updater status|install|update|rollback|backups` run the command line without `--cli` (they used to open the window and ignore the arguments), the program exits with 1 when no window can be opened, and installed as a package it asks for `--workspace` (or `ARMOR_WORKSPACE`) instead of cloning into the folders of the Python environment.
- **Signed commits:** with the policy on, every new commit is checked, not only the last one; the settings file is written whole beside the old one and put in place, and a settings file that cannot be read is no longer taken as *policy off*.
- The evidence lines say when they happened and how long they took.
- The documents say the truth: the repositories are public and the token is optional, the commands carry `--cli`, the guarantees are the real ones, and the comments that came from another ecosystem are gone. The old copy of the package under `build/` is no longer in the repository.
- Tests: 140 (before 120, 6 of them skipped for ever); new ones cover the lock, the journal and its recovery, the backups and the rollback, the order of a batch, the failed installs, the environments, the nested build folders, the command line without `--cli` and the settings.

## [0.1.1] - Portuguese interface

- The interface now speaks Portuguese as well: the eighth language of the family, with the whole table of texts (menus, states, checkpoints, batch actions, About), selectable in the language box of the window.
- A test keeps the Portuguese table with exactly the same keys as English, and the list of languages equal to the tables.

## [0.1.0] - Build trees are forgotten after an install

- After an install the updater forgets the temporary build trees so the next run starts clean and the disk does not fill.

## [0.0.9] - The copy button of the log is an icon

- The button that copies the activity log is now a small icon (two sheets), with the old words as its tooltip, and turns green for a moment when it has copied.

## [0.0.8] - Signed updates are verified

- When the signature policy is switched on, an update is verified against its signature before it is installed, and read-only files left by git in the staging folder no longer stop a clean-up on Windows.
- Tests for the signature check.

## [0.0.7] - A failed write of the evidence is said

- **The evidence file:** when the line of evidence of an install or update attempt cannot be written, the log now says so (it used to return nothing without a word).

## [0.0.6] - The logo shows when the updater is opened from Electro Hobby 3D Updater

- **Real bug, reported by the user:** the window icon and the logo at the top of the window were looked for next to the project's folder, which does not exist when the updater is installed as a package (as Electro Hobby 3D Updater installs it) - so they never showed when opened from there. The icons now live inside the package (`assets/`) and are shipped with it.

## [0.0.5] - The logo was never shown

- **Real bug, reported by the user:** the header of the window and the About window pointed at `images/ARMOR_UPDATER_ICON.svg`, a file that does not exist (the project's icon is `ARMOR_ICON.svg`), so the logo at the top left stayed empty. They now point at the real file.
- **Window and taskbar icon:** an `.ico` with seven sizes (`images/ARMOR_ICON.ico`, made from the SVG) is now shipped, the window is given its icon itself, and on Windows the process gets its own identity so the taskbar shows it and not the one of Python.

## [0.0.4] - The CLI status table glued ROLE straight into STACK

- **Real bug, found while checking the previous fix for real via ELECTRO-HOBBY-3D-UPDATER's own `status --ecosystem all`:** the plain-text `--cli status` table padded ROLE to a fixed 10 characters - correct for HYDRA-UMC/URTC's short role enum (`tool`, `service`, ...), but A.R.M.O.R.'s manifest schema deliberately keeps `role` as free text, several real repos declaring a whole sentence. A fixed pad does nothing once the text is already longer than it, so every A.R.M.O.R. row ran ROLE straight into STACK with no separator at all (`Android operator clientKotlin / Jetpack Compose`). `role_w` is now computed the same way `stack_w` already was (that column had the identical bug fixed once before, for the same reason). New regression test in `tests/test_main.py` locks a real, long role's own separating space in place.

## [0.0.3] - The deploy filter matched none of A.R.M.O.R.'s own real projects

- **Real bug, reported by the user filtering for mobile apps and not finding ARMOR-ANDROID-CONTROL:** the desktop GUI's deploy filter (both the Tkinter and the Qt Quick shell) compared each project's own real, free-text `deployment_target` against HYDRA-UMC's own closed enum (`cm5`/`user-pc`/`mobile`/`wearable`/`dev-server`) with `==` - a straight copy from HYDRA-UMC-UPDATER's own filter, never adapted to A.R.M.O.R.'s deliberately free-text manifest field. None of A.R.M.O.R.'s 15 real projects ever literally equal one of those five strings, so every filter button except "All" silently matched zero projects, not just the mobile one. The same raw text was also fed straight into `i18n.t(f"deploy_{value}")` for the Deploy column, so every row showed a broken string like `deploy_Android 10+` or `deploy_NVIDIA Jetson Orin NX` instead of its own real text.
- New `deploy_category.py` classifies each project's real `deployment_target` text into one of six real hardware-target categories (`field-node`, `server`, `mobile`, `browser`, `workstation`, `shared`) by keyword content, checked against all 15 real manifests in a new test file (`tests/test_deploy_category.py`). `ProjectEntry.deploy_category` is a computed property, so it can never drift out of sync with the manifest's own `deploy` text. The filter now uses this category; the Deploy column now shows each project's own real text unchanged.
- The Tkinter shell's Linux-only default filter (`cm5`, another value no A.R.M.O.R. project ever declares) now defaults to `server` - the real category of A.R.M.O.R.'s own Jetson-based central server.

## [0.0.2]

- `build.bat`/`build-test.bat`/`build.sh`/`build-test.sh` create and use their own project-local `.venv` first, unlike every other A.R.M.O.R. repository's build scripts - a real bug, not a style choice: `run.bat`'s own double-click path (`run-gui.vbs`) launches `.venv\Scripts\pythonw.exe` directly, by design, and that `.venv` never existed because the generic delegator this repo used before never created one.
- Every A.R.M.O.R. repository is now public; the manifest, `pyproject.toml`'s description and every "private ecosystem" reference across the README and source comments described a state that no longer holds. `GITHUB_TOKEN` remains supported (a private fork, or simply to raise the 60/hour unauthenticated ceiling) but is no longer required.

## [0.0.1] - Detects, installs and updates the A.R.M.O.R. ecosystem

- Discovers every `armor.project.json`-carrying repository on disk (no fixed
  project list) and, given a `GITHUB_TOKEN`, every repository GitHub says the
  authenticated account owns whose own manifest declares `ecosystem:
  "A.R.M.O.R."`. Every A.R.M.O.R. repository is private, so remote discovery
  (`github_client.py`) requires that token throughout: it lists
  `/user/repos` rather than a public user's repositories, and sends the same
  bearer token to `raw.githubusercontent.com` for the manifest content
  itself. There is no unauthenticated fallback to fall back to.
- Compares each local checkout's version against GitHub's and performs an
  explicit `install` or `update`. An update is atomic-by-verification: the
  candidate is cloned, merged and built in an independent staging clone
  first, and only promoted (two back-to-back directory renames, the previous
  install kept at `<name>.backup`) once that build actually succeeds - a
  build failure, crash, or full disk before promotion leaves the previous
  installation untouched. A genuinely uncommitted edit to an already-tracked
  file is detected upfront and refused outright, never silently discarded.
- `evidence.py`: every install or update attempt appends one line to
  `<workspace>/.armor-updater/evidence.jsonl` with the project, the version
  and commit before and after, whether it succeeded, and its message.
- A CLI (`main.py`) and an optional Qt Quick desktop shell
  (`gui.py`/`qt_gui.py`/`qml/Main.qml`, `pip install ".[gui]"`) in the
  ecosystem's seven languages (`i18n.py`).
- Built for a private ecosystem from the start: remote discovery and manifest
  fetches require a mandatory `GITHUB_TOKEN` throughout (there is no
  unauthenticated fallback), and the manifest reader matches A.R.M.O.R.'s own
  manifest shape (free-text `role`/`deployment_target`, a plain
  `native_version` string that `armor_project_tool.py` always keeps equal to
  `version` - there is no separate native build file/regex to read).
- A GitHub Actions CI baseline (`.github/workflows/ci.yml`) using the same
  canonical `tools/armor_ci_validate.py`/`tools/_armor_readme_parity.py`/
  `tools/armor_project_tool.py` every other A.R.M.O.R. repository vendors
  from ARMOR-COMMON; its own build/test runs `pip install -e ".[dev]"` then
  `pytest tests -q`.
