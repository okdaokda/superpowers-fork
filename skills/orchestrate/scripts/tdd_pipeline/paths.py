"""Repo-relative path rules shared by plan_check, the lock, scope checks and the hook.

Paths are POSIX, relative to the repository root. A trailing "/" marks a
directory entry, which owns everything beneath it.

Patterns follow the familiar gitignore shape:
- no "/" in the pattern: matches the basename at any depth ("conftest.py",
  "requirements*.txt");
- otherwise: matches the whole path, where "**/" spans any number of
  directories and "*" stays within one ("tests/**/fixtures/*.json").
"""

from __future__ import annotations

import posixpath
import re
from functools import lru_cache


class PathError(ValueError):
    pass


def normalize(path: str) -> str:
    """Validate a repo-relative path and return it normalized.

    Keeps a trailing "/" for directory entries. Rejects absolute paths and
    anything that climbs out of the repository.
    """
    if not isinstance(path, str) or not path.strip():
        raise PathError("empty path")
    raw = path.strip().replace("\\", "/")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise PathError(f"{path!r} is absolute; use a path relative to the repo root")
    is_dir = raw.endswith("/")
    norm = posixpath.normpath(raw)
    if norm == "." or norm.startswith("../") or norm == "..":
        raise PathError(f"{path!r} points outside the repository")
    return norm + "/" if is_dir else norm


def is_dir_entry(path: str) -> bool:
    return path.endswith("/")


def covers(entry: str, path: str) -> bool:
    """True when `entry` (file or dir entry) owns repo path `path`."""
    if is_dir_entry(entry):
        return path.startswith(entry) or path + "/" == entry
    return path == entry


def overlaps(a: str, b: str) -> bool:
    """True when two file/dir entries can refer to the same file."""
    if a == b:
        return True
    if is_dir_entry(a) and b.startswith(a):
        return True
    if is_dir_entry(b) and a.startswith(b):
        return True
    return False


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(pattern: str, path: str) -> bool:
    pattern = pattern.strip()
    if "/" not in pattern.rstrip("/"):
        return bool(_compile(pattern).match(posixpath.basename(path.rstrip("/"))))
    return bool(_compile(pattern.lstrip("/")).match(path))


def matches_any(patterns, path: str) -> str | None:
    """Return the first pattern matching `path`, or None."""
    for p in patterns:
        if matches(p, path):
            return p
    return None
