"""The test lock: lock_tests, check_lock, unlock_tests.

.tests.lock (JSON, committed, tagged `tests-locked`):
    {
      "version": 1,
      "created": "2026-10-18T16:00:00Z",
      "plan": "docs/superpowers/plans/....plan.json",
      "plan_sha256": "...",
      "files": {"tests/test_ops.py": "<sha256 of the git blob>", ...},
      "tests_per_task": {"2": 5, ...},
      "test_dirs": [...], "test_patterns": [...],
      "protected": [...], "shared_files": [...],
      "pipeline_base": "<sha of this plan's first lock>",   (absent: this one)
      "history": [{"kind": "test_fix" | "fix_tasks" | "smoke_fix_tasks", "from": sha, ...}],
      "fix_rounds": 0, "smoke_rounds": 0
    }

A relock (`relock`) is how the pipeline itself replaces the lock: after the
orchestrator repaired a test, or lock_fix_tasks added fix tasks. It commits a
new manifest, tags the old lock commit tests-superseded/<sha10> and moves
tests-locked — from this code, never through a model's shell, where deny
rules keep the tag out of reach. The orchestrator then re-pins the tag, so
only its own relock passes the "tag moved" barrier.

Hashes are of git blobs (what is committed), not of working-tree bytes, so a
checkout with different line-ending settings doesn't look tampered.

check_lock reads the manifest from the tag, never from the ref being checked:
a branch that edits .tests.lock to match its edited tests is still compared
against what was locked — and the edit itself is reported.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import secrets
import sys
from pathlib import Path

from . import gitutil, lessons, paths
from .config import Config
from .gitutil import LOCK_FILE, LOCK_TAG, SUPERSEDED_PREFIX
from .plan import Plan
from .verify import prior_state, verify_red

UNLOCK_WORDS = ["otter", "maple", "harbor", "copper", "lantern", "meadow", "falcon", "cinder", "willow", "quartz"]


def _locked_kind(path: str, manifest: dict) -> str | None:
    """Why `path` falls under the lock, by the manifest's own rules."""
    for d in manifest.get("test_dirs", []):
        if path.startswith(d.rstrip("/") + "/"):
            return "under test_dirs"
    if paths.matches_any(manifest.get("test_patterns", []), path):
        return "test file"
    if paths.matches_any(manifest.get("protected", []), path):
        return "protected"
    return None


def _candidates(root: Path, cfg: Config, plan: Plan) -> list[str]:
    rules = {"test_dirs": cfg["test_dirs"], "test_patterns": cfg["test_patterns"], "protected": cfg["protected"]}
    found = {p for p in gitutil.listed_files(root) if _locked_kind(p, rules)}
    found.update(plan.all_tests())
    found.discard(LOCK_FILE)
    return sorted(found)


def _allowed_change(path: str, cfg: Config, plan: Plan, plan_path: str) -> bool:
    rules = {"test_dirs": cfg["test_dirs"], "test_patterns": cfg["test_patterns"], "protected": cfg["protected"]}
    if path in (LOCK_FILE, plan_path, plan.plan, plan.spec, lessons.LESSONS_REL) or _locked_kind(path, rules):
        return True
    return any(paths.covers(f, path) for t in plan.tasks for f in t.files)


def lock_tests(root: Path, cfg: Config, plan: Plan, plan_path: str) -> tuple[int, list[str]]:
    out: list[str] = []
    if gitutil.tag_exists(root):
        return 1, [f"lock_tests: tag {LOCK_TAG} already exists — the tests are locked. Changing them needs unlock_tests (a human at a terminal)."]
    branch = gitutil.current_branch(root)
    if branch != cfg["main_branch"]:
        return 1, [f"lock_tests: on branch {branch!r}; lock on {cfg['main_branch']!r} so worker branches start from the locked commit"]

    unrelated = [p for p in gitutil.status_paths(root) if not _allowed_change(p, cfg, plan, plan_path)]
    if unrelated:
        return 1, ["lock_tests: uncommitted changes outside the plan's tests, stubs and files — commit or stash them first:"] + [
            f"  {p}" for p in unrelated
        ]

    state = prior_state(root, plan, plan_path)
    vr = verify_red(root, cfg, plan, *state)
    if not vr.ok:
        return 1, ["lock_tests: refused — verify_red fails:"] + [f"  - {v}" for v in vr.violations]
    from .draft import gate

    no_draft = gate(root, cfg, plan, plan_path, *state)
    if no_draft:
        return 1, ["lock_tests: refused — the tests are not shown passable (draft_check):"] + [f"  - {v}" for v in no_draft]

    changed = gitutil.status_paths(root)
    if changed:
        gitutil.git(root, "add", "-A", "--", *changed)

    files = _candidates(root, cfg, plan)
    hashes = gitutil.blob_sha256(root, "", files)  # from the index: exactly what gets committed
    missing = [p for p, h in hashes.items() if h is None]
    if missing:
        return 1, ["lock_tests: these files are in the plan or match the lock rules but are not in git:"] + [f"  {p}" for p in missing]

    manifest = {
        "version": 1,
        "created": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "plan": plan_path,
        "plan_sha256": hashlib.sha256((root / plan_path).read_bytes()).hexdigest(),
        "files": hashes,
        "tests_per_task": vr.tests_per_task,
        "test_dirs": cfg["test_dirs"],
        "test_patterns": cfg["test_patterns"],
        "protected": cfg["protected"],
        "shared_files": cfg["shared_files"],
    }
    prev = _previous_manifest(root, plan_path)
    if prev:
        # A relock after unlock_tests: the pipeline still started at the first
        # lock, and the final review must cover everything merged since then.
        manifest["pipeline_base"] = prev[1].get("pipeline_base") or prev[0]
        manifest["history"] = prev[1].get("history") or []
        manifest["fix_rounds"] = prev[1].get("fix_rounds") or 0
    (root / LOCK_FILE).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    gitutil.git(root, "add", "--", LOCK_FILE)
    total = sum(vr.tests_per_task.values())
    gitutil.git(root, "commit", "-q", "-m", f"Test: Locked {total} tests across {len(plan.tasks)} tasks for {plan_path} (lock_tests)")
    gitutil.git(root, "tag", LOCK_TAG)
    sha = gitutil.out(root, "rev-parse", "--short", "HEAD")

    out.append(f"lock_tests: locked {len(files)} files ({total} tests) at {sha}, tagged {LOCK_TAG}")
    for t in plan.tasks:
        out.append(f"  task {t.id} (wave {t.wave}): {vr.tests_per_task.get(t.id, 0)} test(s) in {', '.join(t.tests) or '—'}")
    return 0, out


def _previous_manifest(root: Path, plan_path: str) -> tuple[str, dict] | None:
    """(lock commit, manifest) of this plan's previous lock, per report.json."""
    try:
        data = json.loads((root / ".pipeline" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sha = data.get("lock_commit") or ""
    if data.get("plan") != plan_path or not sha or data.get("status") == "closed":
        return None
    raw = gitutil.show(root, f"{sha}:{LOCK_FILE}")
    return (sha, json.loads(raw)) if raw is not None else None


def pipeline_base(root: Path) -> str:
    """The first lock of the open pipeline: where the final review's diff starts."""
    m = locked_manifest(root) or {}
    return m.get("pipeline_base") or gitutil.out(root, "rev-parse", f"{LOCK_TAG}^{{commit}}")


def relock(root: Path, cfg: Config, plan: Plan, plan_path: str, tests_per_task: dict[str, int], event: dict) -> tuple[str, str]:
    """Replace the lock with one over what HEAD holds now. Returns (old, new) lock commits.

    The caller has verified the new state (verify_red and its own checks)
    and committed it; the tree must be clean.
    """
    dirty = gitutil.status_paths(root)
    if dirty:
        raise gitutil.GitError("relock: uncommitted changes in the main checkout: " + ", ".join(dirty[:5]))
    old_sha = gitutil.out(root, "rev-parse", f"{LOCK_TAG}^{{commit}}")
    old = locked_manifest(root) or {}
    files = _candidates(root, cfg, plan)
    hashes = gitutil.blob_sha256(root, "HEAD", files)
    missing = [p for p, h in hashes.items() if h is None]
    if missing:
        raise gitutil.GitError("relock: not in git: " + ", ".join(missing))
    plan_blob = gitutil.show(root, f"HEAD:{plan_path}") or b""
    entry = dict(event, **{"from": old_sha, "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    manifest = dict(old)
    manifest.update(
        created=entry["at"],
        plan=plan_path,
        plan_sha256=hashlib.sha256(plan_blob).hexdigest(),
        files=hashes,
        tests_per_task=tests_per_task,
        test_dirs=cfg["test_dirs"],
        test_patterns=cfg["test_patterns"],
        protected=cfg["protected"],
        shared_files=cfg["shared_files"],
        pipeline_base=old.get("pipeline_base") or old_sha,
        history=(old.get("history") or []) + [entry],
    )
    if event.get("kind") == "fix_tasks":
        manifest["fix_rounds"] = int(old.get("fix_rounds") or 0) + 1
    elif event.get("kind") == "smoke_fix_tasks":
        manifest["smoke_rounds"] = int(old.get("smoke_rounds") or 0) + 1
    (root / LOCK_FILE).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    gitutil.git(root, "add", "--", LOCK_FILE)
    total = sum(tests_per_task.values())
    gitutil.git(root, "commit", "-q", "-m", f"Test: Relocked {total} tests for {plan_path} after {event.get('summary') or event.get('kind')} (relock)")
    new_sha = gitutil.out(root, "rev-parse", "HEAD")
    archive = f"{SUPERSEDED_PREFIX}{old_sha[:10]}"
    if not gitutil.ref_exists(root, f"refs/tags/{archive}"):
        gitutil.git(root, "tag", archive, old_sha)
    gitutil.git(root, "tag", "-f", LOCK_TAG, new_sha)
    return old_sha, new_sha


def locked_manifest(root: Path) -> dict | None:
    raw = gitutil.show(root, f"{LOCK_TAG}:{LOCK_FILE}")
    return json.loads(raw) if raw is not None else None


def check_lock(root: Path, ref: str = "HEAD") -> tuple[int, list[str]]:
    if not gitutil.tag_exists(root):
        return 3, [f"check_lock: no {LOCK_TAG} tag — nothing is locked yet (run lock_tests)"]
    manifest = locked_manifest(root)
    if manifest is None:
        return 3, [f"check_lock: {LOCK_TAG} has no {LOCK_FILE}"]
    if not gitutil.ref_exists(root, ref):
        return 2, [f"check_lock: unknown ref {ref!r}"]

    problems: list[str] = []
    locked = manifest["files"]
    current = gitutil.blob_sha256(root, ref, sorted(locked))
    for p in sorted(locked):
        if current[p] is None:
            problems.append(f"deleted   {p}")
        elif current[p] != locked[p]:
            problems.append(f"modified  {p}")
    for p in gitutil.tree_files(root, ref):
        if p == LOCK_FILE or p in locked:
            continue
        why = _locked_kind(p, manifest)
        if why:
            problems.append(f"added     {p} ({why})")
    if gitutil.show(root, f"{ref}:{LOCK_FILE}") != gitutil.show(root, f"{LOCK_TAG}:{LOCK_FILE}"):
        problems.append(f"modified  {LOCK_FILE}")

    if problems:
        return 1, [f"check_lock: {ref} differs from {LOCK_TAG} in {len(problems)} locked path(s):"] + [f"  {p}" for p in problems]
    return 0, [f"check_lock: ok — {ref} matches {LOCK_TAG} ({len(locked)} files)"]


def _person_confirms(intro: list[str], what: str) -> tuple[bool, str]:
    """Ask a person at an interactive terminal to type a random word.

    Claude's shell has no terminal attached, so it can't get past this; it has
    to ask its human partner. (A determined program can fake a terminal — the
    tag pin and check_lock are what catch that; this keeps the honest path
    with the person.)
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False, (
            f"needs a person at an interactive terminal. If you are an agent: stop and ask your human partner to "
            f"run this command themselves, saying what it is for."
        )
    word = f"{secrets.choice(UNLOCK_WORDS)}-{secrets.randbelow(9000) + 1000}"
    for line in intro:
        print(line)
    try:
        typed = input(f"Type {word} to {what}: ").strip()
    except EOFError:
        typed = ""
    return (typed == word), "confirmation did not match"


def _log(root: Path, line: str) -> None:
    log = root / ".pipeline" / "logs" / "unlock.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc).isoformat()} {line}\n")


def unlock_tests(root: Path) -> tuple[int, list[str]]:
    if not gitutil.tag_exists(root):
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            ok, why = _person_confirms([], "unlock")
            return 1, [f"unlock_tests: {why}"]
        return 3, [f"unlock_tests: no {LOCK_TAG} tag — nothing to unlock"]
    sha = gitutil.out(root, "rev-parse", "--short", f"{LOCK_TAG}^{{commit}}")
    ok, why = _person_confirms(
        [f"This removes the test lock (tag {LOCK_TAG} at {sha}). Workers and merges stop being checked against it",
         "until lock_tests runs again."],
        "unlock",
    )
    if not ok:
        return 1, [f"unlock_tests: {why} — still locked"]
    gitutil.git(root, "tag", "-d", LOCK_TAG)
    _log(root, f"unlocked {LOCK_TAG} at {sha}")
    return 0, [
        f"unlock_tests: unlocked (was {sha}). Fix the tests, then run verify_red and lock_tests <plan.json> again.",
    ]


def approve_commit(root: Path, rev: str) -> tuple[int, list[str]]:
    """A person accepts one commit on main that bypassed the pipeline.

    Records it as tag tests-approved/<sha10>, which final_verify honours.
    """
    if not gitutil.ref_exists(root, rev):
        return 2, [f"approve_commit: unknown commit {rev!r}"]
    sha = gitutil.out(root, "rev-parse", f"{rev}^{{commit}}")
    subject = gitutil.out(root, "log", "-1", "--format=%s", sha)
    files = gitutil.out(root, "diff", "--name-only", f"{sha}^1", sha).splitlines()
    ok, why = _person_confirms(
        [f"Approve commit {sha[:10]} \"{subject}\" as a change to main outside the pipeline.",
         f"Files: {', '.join(files[:10])}{' …' if len(files) > 10 else ''}",
         "No locked test or review checked it; final_verify will accept it from now on."],
        "approve",
    )
    if not ok:
        return 1, [f"approve_commit: {why} — not approved"]
    gitutil.git(root, "tag", f"{gitutil.APPROVED_PREFIX}{sha[:10]}", sha)
    _log(root, f"approved {sha} {subject}")
    return 0, [f"approve_commit: {sha[:10]} approved ({gitutil.APPROVED_PREFIX}{sha[:10]})"]
