"""The scenario lock: smoke_lock, the check smoke_run makes, smoke_approve.

.smoke.lock (JSON, committed):
    {"version": 1, "created": "...", "dir": "tests/smoke/",
     "files": {"tests/smoke/test_start.py": "<sha256>", "smoke.yaml": "...", ...},
     "history": [{"kind": "approve", "at": "...", "changed": [...]}]}

Without the TDD pipeline nothing else keeps an agent from "fixing" a failed
scenario by editing it. So smoke_run compares the scenarios, smoke.yaml and
the example env file with this lock, and a run on changed ones is never
counted green. Only smoke_approve — a person at a terminal — moves the lock.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
import sys
from pathlib import Path

from . import util
from .config import CONFIG_NAME, Config

LOCK_FILE = ".smoke.lock"
WORDS = ["otter", "maple", "harbor", "copper", "lantern", "meadow", "falcon", "cinder", "willow", "quartz"]


def locked_paths(cfg: Config) -> list[str]:
    out = util.files_under(cfg.root, cfg.dir)
    for rel in (CONFIG_NAME, cfg["env_example"]):
        if (cfg.root / rel).is_file():
            out.append(rel)
    return sorted(set(out))


def _hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current(cfg: Config) -> dict[str, str]:
    return {p: _hash(cfg.root / p) for p in locked_paths(cfg)}


def manifest(cfg: Config) -> dict | None:
    try:
        return json.loads((cfg.root / LOCK_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def lock_commit(cfg: Config) -> str:
    return util.git_out(cfg.root, "log", "-1", "--format=%H", "--", LOCK_FILE)


def changes(cfg: Config, m: dict) -> list[str]:
    locked, now = m.get("files") or {}, current(cfg)
    out = [f"changed  {p}" for p in sorted(locked) if p in now and now[p] != locked[p]]
    out += [f"removed  {p}" for p in sorted(locked) if p not in now]
    out += [f"added    {p}" for p in sorted(now) if p not in locked]
    return out


def diff(cfg: Config, m: dict) -> str:
    base = lock_commit(cfg)
    paths = sorted(set(m.get("files") or {}) | set(current(cfg)))
    text = util.git_out(cfg.root, "diff", base, "--", *paths) if base else ""
    new = util.git_out(cfg.root, "ls-files", "--others", "--exclude-standard", "--", *paths)
    for p in new.splitlines():
        body = (cfg.root / p).read_text(encoding="utf-8", errors="replace")
        text += f"\n--- /dev/null\n+++ {p} (new, uncommitted)\n" + "".join(f"+{l}\n" for l in body.splitlines())
    return text


def _secret_hits(cfg: Config, paths: list[str]) -> list[str]:
    from .preflight import redactor

    values = redactor(cfg).values()
    hits = []
    for p in paths:
        text = (cfg.root / p).read_text(encoding="utf-8", errors="replace")
        if any(v in text for v in values):
            hits.append(p)
    return hits


def _commit(cfg: Config, paths: list[str], message: str) -> None:
    extra = [p for p in (".gitignore", ".claude/settings.json") if (cfg.root / p).is_file()]
    util.git(cfg.root, "add", "-A", "--", *paths, *extra, LOCK_FILE)
    staged = util.git_out(cfg.root, "diff", "--cached", "--name-only")
    if staged:
        util.git(cfg.root, "commit", "-q", "-m", message, "--", *paths, *extra, LOCK_FILE)


def _write(cfg: Config, files: dict[str, str], history: list[dict], created: str | None = None) -> None:
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    data = {"version": 1, "created": created or now, "dir": cfg.dir, "files": files, "history": history}
    (cfg.root / LOCK_FILE).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def smoke_lock(cfg: Config) -> tuple[int, list[str]]:
    if manifest(cfg) is not None:
        return 3, [f"smoke_lock: {LOCK_FILE} exists — changing locked scenarios goes through smoke_approve, "
                   "which a person runs in their terminal"]
    paths = locked_paths(cfg)
    scenarios = [p for p in paths if p.startswith(cfg.dir) and p.rsplit("/", 1)[-1].startswith("test_")]
    if not scenarios:
        return 1, [f"smoke_lock: no scenarios (test_*.py) under {cfg.dir} — write them first"]
    hits = _secret_hits(cfg, paths)
    if hits:
        return 1, ["smoke_lock: refused — a value from the env file is written into: " + ", ".join(hits)
                   + ". Scenarios read secrets from the environment (os.environ), never contain them."]
    files = {p: _hash(cfg.root / p) for p in paths}
    _write(cfg, files, [])
    _commit(cfg, paths, "Test: Lock smoke scenarios (smoke_lock)")
    return 0, [f"smoke_lock: locked {len(scenarios)} scenario file(s), {len(files)} file(s) in all; committed {LOCK_FILE}"]


def _person_confirms(intro: list[str], what: str) -> tuple[bool, str]:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False, ("needs a person at an interactive terminal. If you are an agent: stop and ask your human "
                       "partner to run smoke_approve themselves, and say which scenario changed and why.")
    word = f"{secrets.choice(WORDS)}-{secrets.randbelow(9000) + 1000}"
    for line in intro:
        print(line)
    try:
        typed = input(f"Type {word} to {what}: ").strip()
    except EOFError:
        typed = ""
    return typed == word, "confirmation did not match"


def smoke_approve(cfg: Config) -> tuple[int, list[str]]:
    m = manifest(cfg)
    if m is None:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return 1, ["smoke_approve: " + _person_confirms([], "approve")[1]]
        return 3, [f"smoke_approve: no {LOCK_FILE} — run smoke_lock first"]
    ch = changes(cfg, m)
    if not ch:
        return 3, ["smoke_approve: the scenarios match the lock — nothing to approve"]
    paths = locked_paths(cfg)
    hits = _secret_hits(cfg, paths)
    if hits:
        return 1, ["smoke_approve: refused — a value from the env file is written into: " + ", ".join(hits)]
    ok, why = _person_confirms(
        ["The smoke scenarios differ from the lock:", *[f"  {c}" for c in ch], "", diff(cfg, m), "",
         "Approving makes these the scenarios a smoke run is judged by."],
        "approve",
    )
    if not ok:
        return 1, [f"smoke_approve: {why} — the lock is unchanged"]
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    history = list(m.get("history") or []) + [{"kind": "approve", "at": now, "changed": ch}]
    removed = [c.split(None, 1)[1] for c in ch if c.startswith("removed")]
    _write(cfg, current(cfg), history, m.get("created"))
    _commit(cfg, paths + removed, "Test: Approve changed smoke scenarios (smoke_approve)")
    return 0, [f"smoke_approve: approved {len(ch)} change(s); {LOCK_FILE} updated and committed"]
