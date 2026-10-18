"""Thin git helpers. Everything the lock checks is read from git objects, not
from the working tree, so a file a worker left uncommitted (or a lock file it
edited in place) cannot change a verdict."""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

LOCK_TAG = "tests-locked"
LOCK_FILE = ".tests.lock"
# Closed pipelines keep their lock here. Not "tests-locked/<plan>": git can't
# hold both a ref and refs nested under the same name, so that would make
# the next `tests-locked` impossible to create.
ARCHIVE_PREFIX = "tests-archive/"
APPROVED_PREFIX = "tests-approved/"
# Locks replaced by a relock the pipeline made itself (a repaired test, fix
# tasks after the final step). Kept so every past lock stays inspectable.
SUPERSEDED_PREFIX = "tests-superseded/"


class GitError(RuntimeError):
    pass


def git(root: Path, *args: str, check: bool = True, input: bytes | None = None) -> subprocess.CompletedProcess:
    res = subprocess.run(["git", *args], cwd=root, capture_output=True, input=input)
    if check and res.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {res.stderr.decode(errors='replace').strip()}")
    return res


def out(root: Path, *args: str) -> str:
    return git(root, *args).stdout.decode().strip()


def ok(root: Path, *args: str) -> bool:
    return git(root, *args, check=False).returncode == 0


def ref_exists(root: Path, ref: str) -> bool:
    return ok(root, "rev-parse", "--verify", "--quiet", ref + "^{commit}")


def tag_exists(root: Path, tag: str = LOCK_TAG) -> bool:
    return ok(root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}")


def show(root: Path, spec: str) -> bytes | None:
    """Contents of `<ref>:<path>` (or `:<path>` for the index), None if absent."""
    res = git(root, "show", spec, check=False)
    return res.stdout if res.returncode == 0 else None


def tree_files(root: Path, ref: str) -> list[str]:
    raw = git(root, "ls-tree", "-r", "-z", "--name-only", ref).stdout.decode()
    return [p for p in raw.split("\0") if p]


def blob_sha256(root: Path, ref: str, paths: list[str]) -> dict[str, str | None]:
    """sha256 of each path's blob at `ref` ("" = the index). None if absent."""
    result: dict[str, str | None] = {}
    if not paths:
        return result
    specs = "".join(f"{ref}:{p}\n" for p in paths).encode()
    proc = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=specs, capture_output=True, check=True)
    data = proc.stdout
    pos = 0
    for p in paths:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].decode()
        pos = nl + 1
        if header.endswith(" missing"):
            result[p] = None
            continue
        size = int(header.split()[2])
        result[p] = hashlib.sha256(data[pos : pos + size]).hexdigest()
        pos += size + 1
    return result


def current_branch(root: Path) -> str:
    return out(root, "rev-parse", "--abbrev-ref", "HEAD")


def status_paths(root: Path) -> list[str]:
    """Changed, staged and untracked (non-ignored) paths, one entry per file."""
    raw = git(root, "status", "--porcelain=v1", "-z", "-uall").stdout.decode()
    paths = []
    entries = raw.split("\0")
    i = 0
    while i < len(entries):
        e = entries[i]
        if not e:
            i += 1
            continue
        code, path = e[:2], e[3:]
        paths.append(path)
        if code[0] in "RC":  # rename/copy: the next entry is the source path
            paths.append(entries[i + 1])
            i += 1
        i += 1
    return paths


def listed_files(root: Path) -> list[str]:
    """Tracked plus untracked-but-not-ignored files in the working tree."""
    raw = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout.decode()
    return sorted({p for p in raw.split("\0") if p and (root / p).is_file()})


def worktrees(root: Path) -> list[dict]:
    raw = out(root, "worktree", "list", "--porcelain")
    items, cur = [], {}
    for line in raw.splitlines() + [""]:
        if not line:
            if cur:
                items.append(cur)
            cur = {}
            continue
        key, _, val = line.partition(" ")
        cur[key] = val or True
    return items


def main_root(start: Path) -> Path:
    """The main checkout's root, also when called from inside a linked worktree."""
    common = Path(out(start, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return common.parent.resolve()
