"""Where this session is. Same rules as the CLI (tools/agent-mailbox, ``place.py``).

Names are not normalized here; the server does that, so the CLI and the hook cannot
disagree. Both sides test the same inputs and expectations.
"""

from __future__ import annotations

import os
import re
import subprocess
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit

MAX_SUBMODULES = 100  # limits of the API
MAX_URL_CHARS = 512
GIT_TIMEOUT_SECONDS = 2


class Place(NamedTuple):
    origin: str | None = None
    submodules: tuple[str, ...] = ()
    branch: str | None = None
    problem: str | None = None  # why git could not answer, when that is not "no repository"


def without_credentials(url: str) -> str | None:
    """The URL without user, password and query. None when it cannot be parsed or is too long."""

    url = url.strip()
    if "://" in url:
        try:
            parts = urlsplit(url)
        except ValueError:
            return None
        url = urlunsplit((parts.scheme, parts.netloc.rpartition("@")[2], parts.path, "", ""))
    else:
        # git@host:path. The part before @ is a login name, but nothing needs it either.
        url = re.sub(r"^[^/:]*(?::[^/@]*)?@", "", url)
    return url if url and len(url) <= MAX_URL_CHARS else None


def _git(folder: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", folder, *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "LC_ALL": "C"},
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )


def locate(folder: str) -> Place:
    try:
        inside = _git(folder, "rev-parse", "--git-dir")
        if inside.returncode != 0:
            if "not a git repository" in inside.stderr:
                return Place()
            return Place(problem="git failed")
        origin = _git(folder, "remote", "get-url", "origin")
        branch = _git(folder, "symbolic-ref", "--quiet", "--short", "HEAD")
        # `git submodule init` copies the URL into the local configuration.
        urls = _git(folder, "config", "--local", "-z", "--get-regexp", r"^submodule\..*\.url$")
    except (OSError, subprocess.TimeoutExpired) as error:
        return Place(problem=f"cannot run git ({type(error).__name__})")
    submodules = [
        cleaned
        for entry in urls.stdout.split("\0")
        for cleaned in [without_credentials(entry.partition("\n")[2])]
        if cleaned
    ]
    return Place(
        origin=without_credentials(origin.stdout) if origin.returncode == 0 else None,
        submodules=tuple(dict.fromkeys(submodules))[:MAX_SUBMODULES],
        branch=branch.stdout.strip() or None,  # None: detached HEAD
    )
