# =============================================================================
# ARMOR-UPDATER - GitHub version lookup: github_client.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Fetches each project's universal manifest from GitHub (raw content at the current commit, or the contents API).
#
# IMPORTANT:
#
# The version of the branch comes from the manifest, not from GitHub Releases. On the release channel (the default) the newest tag vX.Y.Z is
# read with `git ls-remote --tags` and the version shown is the one of that release.
#
# The ecosystem's versioning convention stores the public project version in
# armor.project.json. Builds must keep their native package/firmware
# version synchronized with that manifest; local validation catches drift.
#
# Architecture:
#
#   registry.py
#        |
#        v
#   _read_manifest()   (contents API with a token, otherwise ls-remote + raw at the commit)
#        |
#        v
#   GitHub raw content
#        |
#        v
#   parse_manifest()
#
# stdlib-only:
#
#   urllib
#   concurrent.futures
#   dataclasses
#
# No requests dependency is required.
# =============================================================================
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed,
)
from dataclasses import dataclass, replace

from .project_manifest import (
    ECOSYSTEM_ID,
    MANIFEST_FILE,
    ManifestValidationError,
    ProjectManifest,
    parse_manifest,
)
from .registry import (
    GITHUB_BRANCH,
    GITHUB_OWNER,
    ProjectEntry,
    entry_from_manifest,
)
from .version_parse import Version
from .console_flags import NO_WINDOW
from .updater_core import PROFILE as _PROFILE
from .signature import CHANNEL_RELEASE, current_policy


# ---------------------------------------------------------------------------
# Network configuration
# ---------------------------------------------------------------------------

REQUEST_TIMEOUT_S = 10

# GitHub is being queried for small text files only.
#
# Keeping this moderate avoids turning a simple version checker into a
# high-concurrency crawler.
MAX_CONCURRENT_REQUESTS = 8

USER_AGENT = _PROFILE.user_agent

# Real hosts by default; module-level so tests can point them at a local
# HTTP server instead of mocking urllib itself - real request/response
# round-trips against real fixture servers, same spirit as this
# ecosystem's Go projects using net/http/httptest.
GITHUB_API_BASE = "https://api.github.com"
GITHUB_RAW_BASE = "https://raw.githubusercontent.com"
GITHUB_GIT_BASE = "https://github.com"

# Real, bounded retry for genuinely transient network failures - a
# connection that never got a response (DNS, refused, reset, timeout), or
# a real GitHub secondary rate limit (403/429 carrying a Retry-After
# header, see _retry_after_seconds() below). Every OTHER definitive HTTP
# response, even an error one (404/500, or the hourly PRIMARY rate limit -
# see describe_http_error()), is never retried here: GitHub already
# answered, retrying would not change that answer within this process's
# own lifetime, only spend more of the rate limit.
RETRY_MAX_ATTEMPTS = 3
RETRY_BACKOFF_BASE_S = 0.5
#: The longest Retry-After that is waited for. A longer one is not slept through: the call fails and says when to try again.
RETRY_AFTER_MAX_S = 120.0


def _retry_after_seconds(exc: urllib.error.HTTPError) -> float | None:
    """GitHub's real secondary-rate-limit signal: a 403/429 response
    carrying a `Retry-After` header telling the caller exactly how many
    seconds to wait - short (seconds, not minutes) and genuinely worth
    retrying within this same process, unlike the hourly PRIMARY rate
    limit (`X-RateLimit-Reset`, handled separately by
    `describe_http_error()` below) which can be tens of minutes away and
    isn't worth blocking a foreground CLI run for."""
    if exc.code not in (403, 429) or exc.headers is None:
        return None
    raw = exc.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def is_primary_rate_limited(exc: urllib.error.HTTPError) -> bool:
    """True when `exc` is GitHub's real PRIMARY (hourly) rate limit - a
    403/429 with `X-RateLimit-Remaining: 0` - as opposed to a real 404,
    a genuine permission error, or the SECONDARY rate limit
    `_urlopen_with_retries` already retries via `Retry-After`. Extracted
    from `describe_http_error()`'s own detection so a caller that needs
    to make a real decision (stop burning the rest of a batch against an
    already-exhausted budget, not just describe one failure) does not
    have to duplicate this condition or string-match a message."""
    return exc.code in (403, 429) and exc.headers is not None and exc.headers.get("X-RateLimit-Remaining") == "0"


def describe_http_error(exc: urllib.error.HTTPError) -> str:
    """A real, actionable message for an HTTPError - found while
    auditing the code: every HTTPError used to
    become the same opaque `f"HTTP {code}"`, including GitHub's own
    PRIMARY rate limit (a 403/429 with `X-RateLimit-Remaining: 0`), which
    is genuinely transient and tells the caller exactly when it resets
    (`X-RateLimit-Reset`) - a real, common failure mode when running
    status/discovery across every A.R.M.O.R. repository without a
    `GITHUB_TOKEN` (unauthenticated requests are capped at 60/hour;
    an authenticated call raises that to ~5000/hour)."""
    headers = exc.headers
    wait = _retry_after_seconds(exc)
    if wait is not None and wait > RETRY_AFTER_MAX_S and not is_primary_rate_limited(exc):
        try:
            again = (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat(timespec="minutes")
        except (OverflowError, ValueError):
            return f"HTTP {exc.code} - GitHub asks to wait longer than a clock can say"
        return f"rate limited by GitHub - try again at {again}"
    if is_primary_rate_limited(exc):
        reset_raw = headers.get("X-RateLimit-Reset")
        if reset_raw is not None:
            try:
                reset_at = datetime.fromtimestamp(int(reset_raw), tz=timezone.utc)
            except (TypeError, ValueError, OSError, OverflowError):
                pass
            else:
                return (
                    f"rate limited by GitHub - resets at {reset_at.isoformat()} "
                    "(unauthenticated requests are capped at 60/hour; set GITHUB_TOKEN to raise the limit)"
                )
    return f"HTTP {exc.code}"


def _urlopen_with_retries(
    request: urllib.request.Request,
    *,
    timeout: float,
    max_attempts: int | None = None,
    backoff_base_s: float | None = None,
    opener=urllib.request.urlopen,
    sleep=time.sleep,
) -> bytes:
    """Open `request`, retrying up to `max_attempts` times on a transient
    network failure (URLError/TimeoutError/socket.timeout/OSError, or a
    real GitHub secondary rate limit - see `_retry_after_seconds()`).
    Never retries any other HTTPError, a real response GitHub already
    gave us. Waits `backoff_base_s * 2**attempt` between network-failure
    retries, or the server's own `Retry-After` value for a secondary rate
    limit. `opener`/`sleep` are injectable so tests can exercise the real
    retry/backoff logic without real network flakiness or real
    wall-clock delay. `max_attempts`/`backoff_base_s` default to the
    module-level constants, read here (not as literal defaults) so tests
    can also monkeypatch those constants directly for callers - like
    every real caller in this module - that never override them
    explicitly."""
    if max_attempts is None:
        max_attempts = RETRY_MAX_ATTEMPTS
    if backoff_base_s is None:
        backoff_base_s = RETRY_BACKOFF_BASE_S
    attempt = 0
    while True:
        attempt += 1
        try:
            with opener(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            retry_after = _retry_after_seconds(exc)
            if retry_after is None or attempt >= max_attempts or retry_after > RETRY_AFTER_MAX_S:
                raise
            sleep(retry_after)
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException):
            # HTTPException: the answer was cut in the middle (IncompleteRead) or was not an HTTP answer
            if attempt >= max_attempts:
                raise
            sleep(backoff_base_s * (2 ** (attempt - 1)))


# ---------------------------------------------------------------------------
# Reading a manifest that is not stale
# ---------------------------------------------------------------------------
#
# raw.githubusercontent.com is served from a cache that can keep the previous file for a few minutes after a push, so "up to date" could be said about a repository that has just
# published a new version (the update itself runs `git fetch` and does see it). A manifest is therefore read in this order:
#
#   * with a token: the contents API with the branch as `ref` (not cached, and a token has the rate budget for it);
#   * without one: `git ls-remote` gives the commit the branch points to now, and the file is read from raw at that commit - a URL that has never been requested before cannot be stale,
#     and it does not use the 60 requests an hour an unauthenticated API client has;
#   * when neither works (no git, the API refused): the branch URL of raw, as before.
#
# A 404 from the first two is an answer (the repository has no manifest at that revision), not a reason to try the cache.

LS_REMOTE_TIMEOUT_S = 20


def _remote_tip(owner: str, name: str, branch: str) -> str | None:
    """The commit the branch of a public repository points to right now (`git ls-remote`), or None when git is missing, the repository or branch does not exist or it times out."""
    environment = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        completed = subprocess.run(
            ["git", "ls-remote", f"{GITHUB_GIT_BASE}/{owner}/{name}", f"refs/heads/{branch}"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=LS_REMOTE_TIMEOUT_S, check=False, env=environment, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    for line in completed.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.strip() == f"refs/heads/{branch}" and len(sha) == 40:
            return sha
    return None


def _manifest_candidates(owner: str, name: str, branch: str, token: str) -> list[tuple[str, str, bool]]:
    """(url, Accept header, a 404 here is final) in the order they are tried."""
    candidates: list[tuple[str, str, bool]] = []
    if token:
        ref = urllib.parse.quote(branch, safe="")
        candidates.append((f"{GITHUB_API_BASE}/repos/{owner}/{name}/contents/{MANIFEST_FILE}?ref={ref}", "application/vnd.github.raw+json", True))
    else:
        tip = _remote_tip(owner, name, branch)
        if tip:
            candidates.append((f"{GITHUB_RAW_BASE}/{owner}/{name}/{tip}/{MANIFEST_FILE}", "text/plain,*/*", True))
    candidates.append((f"{GITHUB_RAW_BASE}/{owner}/{name}/{branch}/{MANIFEST_FILE}", "text/plain,*/*", True))
    return candidates


def _read_manifest(owner: str, name: str, branch: str, token: str = "") -> tuple[str, str]:
    """(text, url) of the repository's manifest at the tip of `branch`, read without the stale cache whenever it can be. Raises urllib's HTTPError / URLError / OSError like a plain
    request would; a 404 is raised as such at once."""
    candidates = _manifest_candidates(owner, name, branch, token)
    last_error: Exception | None = None
    for url, accept, final_404 in candidates:
        headers = {"User-Agent": USER_AGENT, "Accept": accept}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            return _urlopen_with_retries(request, timeout=REQUEST_TIMEOUT_S).decode("utf-8", errors="replace"), url
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and final_404:
                raise
            last_error = exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException) as exc:
            last_error = exc
    assert last_error is not None
    raise last_error


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class RemoteStatus:
    """
    Result of looking up one project's remote version.

    version:
        Parsed semantic version, or None when the lookup failed.

    error:
        Human-readable reason for failure, or None when successful.

    http_status:
        HTTP status code when GitHub returned an HTTP error.

    url:
        Raw manifest URL that was queried. This is useful for verbose diagnostics.

    """

    entry: ProjectEntry

    version: Version | None

    error: str | None = None

    http_status: int | None = None

    url: str | None = None

    manifest: ProjectManifest | None = None
    #: The commit of the release tag compared with (release channel only).
    commit: str = ""


@dataclass(frozen=True)
class RemoteDiscovery:
    """Projects positively identified by their own GitHub manifest."""

    projects: tuple[RemoteStatus, ...]
    errors: tuple[str, ...]


def _fetch_discovered_manifest(owner: str, name: str, branch: str, token: str = "") -> RemoteStatus | None:
    """Return a project only when its own manifest opts into A.R.M.O.R.

    Every A.R.M.O.R. repository is public, so `token` is optional here - an
    unauthenticated read of a public repository's raw content always works;
    passing one only raises the caller's overall rate-limit budget.
    """
    try:
        text, url = _read_manifest(owner, name, branch, token)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"{name}: manifest {describe_http_error(exc)}") from exc
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException) as exc:
        raise RuntimeError(f"{name}: manifest lookup failed: {exc}") from exc

    try:
        manifest = parse_manifest(text, expected_name=name)
    except ManifestValidationError as exc:
        # A repository that exposes this exact manifest path is relevant to
        # the maintainer even when it is malformed; surface it in workflow
        # logs rather than silently treating it as a non-ecosystem project.
        raise RuntimeError(f"{name}: invalid manifest: {exc}") from exc

    if manifest.ecosystem != ECOSYSTEM_ID:
        return None
    return RemoteStatus(
        entry=replace(entry_from_manifest(manifest), default_branch=branch),
        version=Version.from_string(manifest.version),
        url=url,
        manifest=manifest,
    )


class MissingTokenError(RuntimeError):
    """Raised only by a caller that explicitly requires a token (none in
    this module by default): every A.R.M.O.R. repository is public, so
    discovery itself never needs one - kept for a private fork, or a caller
    that wants to force an authenticated call to raise the 60/hour ceiling."""


def discover_remote_projects(
    owner: str = "JuanenRac",
    *,
    token: str | None = None,
) -> RemoteDiscovery:
    """Discover every A.R.M.O.R. repository, no fixed list.

    GitHub's repository listing is only a candidate list. A repository joins
    the ecosystem only after its own root manifest validates and declares
    ``ecosystem: A.R.M.O.R.``. A newly pushed repository therefore appears on
    the next dashboard or updater scan without an index.html edit.

    Every A.R.M.O.R. repository is public, so this lists the account's own
    public repositories (``/users/{owner}/repos``) - the same endpoint and
    the same unauthenticated-by-default design. A token (``GITHUB_TOKEN``, or the `token`
    argument) is optional: an unauthenticated call works, just capped at
    GitHub's 60-requests/hour ceiling; an authenticated one raises that to
    ~5000/hour and would also see a private fork of this ecosystem.
    """
    resolved_token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if resolved_token:
        headers["Authorization"] = f"Bearer {resolved_token}"

    candidates: list[tuple[str, str]] = []
    page = 1
    while True:
        url = f"{GITHUB_API_BASE}/users/{owner}/repos?type=owner&per_page=100&page={page}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            payload = json.loads(_urlopen_with_retries(request, timeout=REQUEST_TIMEOUT_S).decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            # Found while diagnosing a real report of repeated GitHub
            # refreshes silently listing fewer and fewer projects (42 ->
            # 9 -> 0): the raw `str(exc)` this used to embed here (a bare
            # "HTTP Error 403: rate limit exceeded") never told the
            # caller it was the hourly PRIMARY rate limit, when it
            # resets, or that GITHUB_TOKEN raises the limit - all of
            # which describe_http_error() already knows how to say.
            raise RuntimeError(f"unable to list GitHub repositories for {owner}: {describe_http_error(exc)}") from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            raise RuntimeError(f"unable to list GitHub repositories for {owner}: {exc}") from exc
        if not isinstance(payload, list):
            raise RuntimeError(f"unexpected GitHub repository-list response for {owner}")
        for item in payload:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                branch = item.get("default_branch")
                candidates.append((item["name"], branch if isinstance(branch, str) and branch else "main"))
        if len(payload) < 100:
            break
        page += 1

    discovered: list[RemoteStatus] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS, thread_name_prefix=_PROFILE.thread_prefix("discovery")) as pool:
        futures = {pool.submit(_fetch_discovered_manifest, owner, name, branch, resolved_token): name for name, branch in candidates}
        for future in as_completed(futures):
            try:
                status = future.result()
            except RuntimeError as exc:
                errors.append(str(exc))
                continue
            if status is not None:
                discovered.append(released_status(status))

    discovered.sort(key=lambda status: status.entry.name.casefold())
    return RemoteDiscovery(projects=tuple(discovered), errors=tuple(sorted(errors)))


# ---------------------------------------------------------------------------
# One project
# ---------------------------------------------------------------------------

def _fetch_one(
    entry: ProjectEntry,
    token: str = "",
) -> RemoteStatus:
    """
    Fetch and parse the version for one project.

    This function intentionally never raises ordinary network/HTTP errors
    to the caller. A single broken repository must not abort the complete
    ecosystem scan. Every A.R.M.O.R. repository is public, so `token` is
    optional here too.
    """

    branch = entry.default_branch or GITHUB_BRANCH
    url = f"{GITHUB_RAW_BASE}/{GITHUB_OWNER}/{entry.name}/{branch}/{MANIFEST_FILE}"

    try:
        text, url = _read_manifest(GITHUB_OWNER, entry.name, branch, token)

    except urllib.error.HTTPError as exc:
        # Typical cases:
        #
        #   404 -> version file/repository/path disappeared
        #   403 -> rate limit (see describe_http_error() - distinguished from a
        #          real access restriction) or access restriction
        #   429 -> too many requests
        #   500+ -> GitHub/server problem
        #
        return RemoteStatus(
            entry=entry,
            version=None,
            error=describe_http_error(exc),
            http_status=exc.code,
            url=url,
        )

    except urllib.error.URLError as exc:
        reason = getattr(
            exc,
            "reason",
            "unknown network error",
        )

        return RemoteStatus(
            entry=entry,
            version=None,
            error=f"network error: {reason}",
            url=url,
        )

    except (TimeoutError, socket.timeout):
        return RemoteStatus(
            entry=entry,
            version=None,
            error=f"timed out after {REQUEST_TIMEOUT_S}s",
            url=url,
        )

    except (OSError, http.client.HTTPException) as exc:
        return RemoteStatus(
            entry=entry,
            version=None,
            error=f"OS/network error: {exc}",
            url=url,
        )

    except Exception as exc:
        # Last-resort protection:
        #
        # One unexpected parser/network implementation error should still
        # become an "unknown" project instead of killing all 44/45 lookups.
        return RemoteStatus(
            entry=entry,
            version=None,
            error=f"unexpected error: {type(exc).__name__}: {exc}",
            url=url,
        )

    # -----------------------------------------------------------------------
    # Manifest and version parsing
    # -----------------------------------------------------------------------

    try:
        manifest = parse_manifest(text, expected_name=entry.name)
        version = Version.from_string(manifest.version)
    except ManifestValidationError as exc:
        return RemoteStatus(
            entry=entry,
            version=None,
            error=f"invalid project manifest: {exc}",
            url=url,
        )

    return RemoteStatus(
        entry=entry,
        version=version,
        error=None,
        http_status=None,
        url=url,
        manifest=manifest,
    )


# ---------------------------------------------------------------------------
# The release that would be installed
# ---------------------------------------------------------------------------

_TAG_REF = re.compile(r"([0-9a-f]{40})\s+refs/tags/(v([0-9]+\.[0-9]+\.[0-9]+(?:\.[0-9]+)?))(\^\{\})?")


def _newest_release(owner: str, name: str) -> tuple[str, str] | None:
    """(version, commit) of the newest tag vX.Y.Z of the repository, ("", "") when it has none and None when it cannot be asked. No API quota is spent."""
    try:
        done = subprocess.run(["git", "ls-remote", "--tags", f"{GITHUB_GIT_BASE}/{owner}/{name}"], capture_output=True, encoding="utf-8", errors="replace",
                              timeout=REQUEST_TIMEOUT_S * 3, creationflags=NO_WINDOW, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    commits: dict[str, str] = {}
    for sha, _tag, version, peeled in _TAG_REF.findall(done.stdout):
        if peeled or version not in commits:   # the peeled line is the commit of an annotated tag
            commits[version] = sha
    if not commits:
        return "", ""
    newest = max(commits, key=lambda text: tuple(int(part) for part in text.split(".")) + (0,) * (4 - len(text.split("."))))
    return newest, commits[newest]


def released_status(status: "RemoteStatus") -> "RemoteStatus":
    """On the release channel the version to compare with is the one of the newest release tag (what would be installed), not the one of the main branch. The signature of the
    tag is checked when it is installed."""
    if status.version is None or current_policy().channel != CHANNEL_RELEASE:
        return status
    found = _newest_release(GITHUB_OWNER, status.entry.name)
    if found is None:
        return replace(status, version=None, error="the release tags could not be read")
    if not found[0]:
        return replace(status, version=None, error="no release tag vX.Y.Z")
    return replace(status, version=Version.from_string(found[0]), commit=found[1])


# ---------------------------------------------------------------------------
# All projects
# ---------------------------------------------------------------------------

def _fetch_released(entry: ProjectEntry, token: str) -> RemoteStatus:
    return released_status(_fetch_one(entry, token))


def fetch_all(
    entries: list[ProjectEntry],
    progress=None,
    *,
    token: str | None = None,
) -> dict[str, RemoteStatus]:
    """
    Fetch the latest GitHub version for every given entry.

    Parameters
    ----------
    entries:
        Projects to query.

        Discovered local or remote project entries. The caller must supply
        them; this module deliberately has no fixed project catalogue.

    progress:
        Optional callback:

            progress(done, total)

        It is called after each individual request completes.

    Returns
    -------
    dict[str, RemoteStatus]

        Dictionary keyed by project name.

    Notes
    -----
    Requests are performed concurrently, but the concurrency is intentionally
    limited to MAX_CONCURRENT_REQUESTS.

    Results are inserted as soon as each request completes. Therefore the
    dictionary's insertion order is completion order. Consumers can apply
    their own family/name ordering after discovery.
    """

    targets = entries

    results: dict[str, RemoteStatus] = {}

    total = len(targets)
    done = 0

    if total == 0:
        return results

    resolved_token = token if token is not None else os.environ.get("GITHUB_TOKEN", "")

    with ThreadPoolExecutor(
        max_workers=MAX_CONCURRENT_REQUESTS,
        thread_name_prefix=_PROFILE.thread_prefix("github"),
    ) as pool:

        futures = {
            pool.submit(
                _fetch_released,
                entry,
                resolved_token,
            ): entry
            for entry in targets
        }

        for future in as_completed(futures):
            entry = futures[future]

            try:
                status = future.result()

            except Exception as exc:
                # This should normally never happen because _fetch_one already
                # converts expected failures into RemoteStatus. It is kept as
                # a final isolation boundary anyway.
                status = RemoteStatus(
                    entry=entry,
                    version=None,
                    error=(
                        "worker failure: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    url=f"{GITHUB_RAW_BASE}/{GITHUB_OWNER}/{entry.name}/{entry.default_branch or GITHUB_BRANCH}/{MANIFEST_FILE}",
                )

            results[
                status.entry.name
            ] = status

            done += 1

            if progress is not None:
                progress(
                    done,
                    total,
                )

    return results
