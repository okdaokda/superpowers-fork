"""draft_check: are the tests passable by an honest implementation of the spec?

verify_red proves a test fails on a stub for the right reason; it can't see a
test that fails on *every* implementation — say, one that reads an ORM
object's attribute after the session expired it. The stub raises before the
test gets that far. Such a test is found only by running it against real
code, and before the lock there is none. So a cheap model writes some, from
the spec alone, without seeing a single test:

  1. a copy of the project in a temp dir outside the repository — plain
     files, no .git (the tests would be one `git show` away), no test_dirs,
     nothing matching test_patterns (conftest.py included);
  2. one `claude -p` turn on draft_model per task not yet implemented, wave
     by wave, the tasks of a wave in parallel; no shell, no test feedback,
     and reading anywhere in the main checkout denied by settings — the copy
     is all it sees. Writes outside the wave's files are thrown away;
  3. the current tests copied in, one run, per-task verdicts.

Every failing test is then the strong model's call (write-tests): the test
is wrong — fix it in the repo and add a lesson — or the draft is — fix the
draft in the copy, by the spec, and `--rerun`. Exit 0 only when every
drafted task's tests pass. The verdict is recorded in
.pipeline/logs/draft-check.json with the hash of every test file;
with `draft_check: true` in pipeline.yaml (off by default), lock_tests insists on a passing record matching the tests it locks, and on
the copy being gone (`--clean`): code that saw no test is still code a
worker could copy.

The orchestrator uses the same machinery for one task (`draft_one`) before
it lets the test fixer touch a test the strong model blamed.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import adapters, gitutil, lessons, paths, runner, worker
from .adapters.base import PASSED
from .config import Config
from .plan import Plan, Task
from .report import now
from .verify import prior_state

RECORD_REL = ".pipeline/logs/draft-check.json"
DRAFT_ID = "draft"


@dataclass
class DraftResult:
    ok: bool = False
    copy: Path | None = None
    lines: list[str] = field(default_factory=list)
    failures: dict[str, list[str]] = field(default_factory=dict)  # task id → "file::name — message"
    passed_tasks: list[str] = field(default_factory=list)
    output: str = ""
    errors: list[str] = field(default_factory=list)  # draft turns that failed (no draft written)
    tokens: dict = field(default_factory=dict)


# ------------------------------------------------------------------ which files


def is_test_path(p: str, cfg: Config, plan: Plan) -> bool:
    if p in plan.all_tests():
        return True
    if any(p.startswith(d.rstrip("/") + "/") for d in cfg["test_dirs"]):
        return True
    return bool(paths.matches_any(cfg["test_patterns"], p))


def _skipped(p: str, cfg: Config, plan: Plan) -> bool:
    top = p.split("/", 1)[0]
    if top in (".git", cfg["worktrees_dir"].strip("/")) or p.startswith(worker.LOGS_REL + "/"):
        return True
    return is_test_path(p, cfg, plan)


def test_files(root: Path, cfg: Config, plan: Plan) -> list[str]:
    return [p for p in gitutil.listed_files(root) if is_test_path(p, cfg, plan) and not _skipped_dirs(p, cfg)]


def _skipped_dirs(p: str, cfg: Config) -> bool:
    return p.split("/", 1)[0] == cfg["worktrees_dir"].strip("/") or p.startswith(worker.LOGS_REL + "/")


def make_copy(root: Path, cfg: Config, plan: Plan) -> Path:
    """The project without its tests and without git, in a fresh temp dir."""
    base = Path(tempfile.mkdtemp(prefix="tdd-draft-")).resolve()
    copy = base / "project"
    copy.mkdir()
    for p in gitutil.listed_files(root):
        if _skipped(p, cfg, plan):
            continue
        dst = copy / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / p, dst)
    return copy


def remove_copy(copy: Path | None) -> None:
    if copy and copy.exists():
        shutil.rmtree(copy.parent if copy.name == "project" else copy, ignore_errors=True)


def _snapshot(copy: Path) -> dict[str, bytes]:
    out = {}
    for f in copy.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts:
            out[f.relative_to(copy).as_posix()] = f.read_bytes()
    return out


def _env(cfg: Config, plan: Plan, copy: Path) -> dict[str, str]:
    # A slot of its own, past the tasks' and main's ports.
    return runner.task_env(cfg, DRAFT_ID, cfg["port_base"] + len(plan.tasks) + 1, copy)


def _put_tests(root: Path, copy: Path, files: list[str]) -> None:
    for p in files:
        dst = copy / p
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / p, dst)


def _drop_tests(copy: Path, cfg: Config, plan: Plan) -> None:
    for f in list(copy.rglob("*")):
        if f.is_file():
            rel = f.relative_to(copy).as_posix()
            if is_test_path(rel, cfg, plan):
                f.unlink()


# ------------------------------------------------------------------ drafting


def targets(plan: Plan, implemented: set[str], reopened: set[str]) -> list[Task]:
    """Tasks whose tests need a draft: not wave 0, not already implemented."""
    return [t for t in plan.tasks if t.wave >= 1 and t.id not in implemented]


def prompt(task: Task, plan: Plan, changes_code: bool) -> str:
    what = (
        "These files already hold merged code from earlier tasks; change it so that this task — a later fix or "
        "extension — holds as the spec and plan describe."
        if changes_code
        else "These files hold stubs (signatures raising NotImplementedError); replace them with the real implementation."
    )
    return (
        "You are writing a throwaway implementation of one task of a plan, from its spec alone. It is used to check "
        "that the task's tests — written separately, by someone else — can be passed by an honest implementation of "
        "the spec. The tests are deliberately not in this directory. Don't look for them: reading outside this "
        "directory is blocked, and code shaped after tests would defeat the check.\n\n"
        f"Task {task.id}: {task.desc}\n\n"
        f"Spec: {plan.spec}\nPlan: {plan.plan} — your task is the section for Task {task.id}: its Interfaces, "
        "Behavior and Edge cases, and the test-case table (input → expected), which is part of the specification.\n"
        f"Files to write: {', '.join(task.files)}\n{what}\n\n"
        "Code of the earlier tasks is already in place; use it. Change only the files above — edits elsewhere are "
        "discarded. There is no shell; you can't run anything, so reason carefully instead. Implement the general "
        "behavior the spec describes, not just the table's rows.\n\n"
        "End your reply with one line `DRAFT: <what you wrote, under 30 words>`.\n"
    )


def _settings(root: Path, base: Path) -> Path:
    """Plugins off (as for workers) and the whole main checkout closed to reading."""
    path = base / "draft-settings.json"
    path.write_text(json.dumps(worker.worker_settings(root, deny_read=[root]), indent=2) + "\n", encoding="utf-8")
    return path


def _turn(root: Path, cfg: Config, plan: Plan, copy: Path, task: Task, text: str, log, sleep) -> worker.Turn:
    settings = _settings(root, copy.parent)
    cmd = worker.build_command(cfg, model=cfg["draft_model"], session="", settings_path=settings, test_command=None, add_dirs=[])
    env = _env(cfg, plan, copy)
    env.update(TDD_SETTINGS=str(settings), TDD_TASK_ID=task.id, TDD_MODEL=cfg["draft_model"], TDD_ITERATION="1", TDD_SESSION="", TDD_ESCALATION="0")
    waited, k = 0, 0
    while True:
        t = worker.run_turn(cmd, text, copy, env, cfg["worker_timeout"], role="draft")
        if not t.rate_limited:
            return t
        backoff = cfg["rate_limit_backoff"] or [60]
        delay = backoff[min(k, len(backoff) - 1)]
        k += 1
        if waited + delay > cfg["rate_limit_max_wait"]:
            return t
        log(f"draft {task.id}: rate limited, waiting {delay}s")
        sleep(delay)
        waited += delay


def draft_tasks(
    root: Path, cfg: Config, plan: Plan, copy: Path, tasks: list[Task], fixes: set[str], log=print, sleep=None,
    tokens: dict | None = None,
) -> tuple[list[str], list[str]]:
    """Draft `tasks` into the copy, wave by wave. Returns (notes, errors); adds spend to `tokens`."""
    import time

    sleep = sleep or time.sleep
    notes: list[str] = []
    errors: list[str] = []
    lock = threading.Lock()
    for wave in sorted({t.wave for t in tasks}):
        group = [t for t in tasks if t.wave == wave]
        before = _snapshot(copy)

        def one(t: Task) -> None:
            turn = _turn(root, cfg, plan, copy, t, prompt(t, plan, t.id in fixes), log, sleep)
            with lock:
                if tokens is not None:
                    for k, v in turn.tokens.items():
                        tokens[k] = tokens.get(k, 0) + v
                if turn.is_error:
                    errors.append(f"task {t.id}: the draft turn failed ({turn.result[:200]!r})")
                log(f"draft {t.id}: {turn.line('DRAFT') or ('error' if turn.is_error else 'done')}")

        with ThreadPoolExecutor(max_workers=cfg["parallel"]) as pool:
            for f in [pool.submit(one, t) for t in group]:
                f.result()
        after = _snapshot(copy)
        allowed = [f for t in group for f in t.files]
        for p in sorted(set(before) | set(after)):
            if before.get(p) == after.get(p) or any(paths.covers(f, p) for f in allowed):
                continue
            notes.append(f"wave {wave}: discarded a draft write outside the tasks' files: {p}")
            if p in before:
                (copy / p).write_bytes(before[p])
            else:
                (copy / p).unlink(missing_ok=True)
    return notes, errors


def run_tests(root: Path, cfg: Config, plan: Plan, copy: Path, judged: list[Task], tests: list[str] | None = None) -> DraftResult:
    """Copy the current tests into the copy and run them; verdict per judged task."""
    _drop_tests(copy, cfg, plan)
    files = tests if tests is not None else test_files(root, cfg, plan)
    _put_tests(root, copy, files)
    res = DraftResult(copy=copy)
    if cfg["setup_cmd"]:
        cmd = runner.expand(cfg["setup_cmd"], root=root, worktree=copy, task_id=DRAFT_ID)
        s = runner.run_shell(cmd, cwd=copy, timeout=cfg["test_timeout"], env=_env(cfg, plan, copy))
        if s.rc != 0:
            res.lines.append(f"draft_check: setup_cmd failed in the copy (exit {s.rc}):\n{runner.tail(s.output, 20)}")
            return res
    planned = [p for t in judged for p in t.tests]
    report = adapters.get(cfg["runner"]).run_detailed(
        cfg["test_cmd"], planned, root=root, cwd=copy, timeout=cfg["test_timeout"],
        env=_env(cfg, plan, copy),
    )
    res.output = report.result.output if report.result else ""
    if report.fatal:
        res.lines.append(f"draft_check: {report.fatal}")
        return res
    by_file = report.by_file()
    for t in judged:
        bad = []
        for f in t.tests:
            if f in report.collection_errors:
                bad.append(f"{f} — does not import/collect: {report.collection_errors[f]}")
            cases = by_file.get(f, [])
            if not cases and f not in report.collection_errors:
                bad.append(f"{f} — no tests collected")
            for c in cases:
                if c.outcome != PASSED:
                    bad.append(f"{c.file}::{c.name} — {c.outcome}: {c.message}")
        if bad:
            res.failures[t.id] = bad
            res.lines.append(f"task {t.id} (wave {t.wave}): FAILED on the draft — {len(bad)} test(s)")
            res.lines.extend(f"    {b}" for b in bad)
        else:
            res.passed_tasks.append(t.id)
            res.lines.append(f"task {t.id} (wave {t.wave}): passed on the draft")
    res.ok = not res.failures
    return res


# ------------------------------------------------------------------ record


def _hashes(root: Path, files: list[str]) -> dict[str, str]:
    return {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in files}


def _write_record(root: Path, plan_path: str, res: DraftResult, files: list[str], drafted: list[str], notes: list[str]) -> None:
    p = root / RECORD_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({
        "created": now(),
        "plan": plan_path,
        "copy": str(res.copy) if res.copy else "",
        "ok": res.ok,
        "drafted": drafted,
        "passed": res.passed_tasks,
        "failures": res.failures,
        "notes": notes,
        "tests": _hashes(root, files),
    }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _read_record(root: Path) -> dict | None:
    try:
        return json.loads((root / RECORD_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def gate(root: Path, cfg: Config, plan: Plan, plan_path: str, implemented: set[str], reopened: set[str]) -> list[str]:
    """Why lock_tests must refuse for want of a draft check ([] = fine)."""
    if not cfg["draft_check"]:
        return []
    need = [t.id for t in targets(plan, implemented, reopened)]
    if not need:
        return []
    rec = _read_record(root)
    how = f"run draft_check {plan_path} until it exits 0, then draft_check --clean"
    if rec is None or rec.get("plan") != plan_path:
        return [f"no draft check for this plan — {how}"]
    problems = []
    if not rec.get("ok"):
        problems.append(f"the last draft check failed ({', '.join(sorted(rec.get('failures') or {}))}) — {how}")
    missing = [t for t in need if t not in (rec.get("passed") or [])]
    if missing and rec.get("ok"):
        problems.append(f"the draft check did not cover task(s) {', '.join(missing)} — {how}")
    files = test_files(root, cfg, plan)
    cur = _hashes(root, files)
    if cur != (rec.get("tests") or {}):
        changed = sorted(set(cur) ^ set(rec.get("tests") or {}) | {p for p in cur if cur[p] != (rec.get("tests") or {}).get(p)})
        problems.append(f"tests changed since the draft check passed ({', '.join(changed[:5])}) — run draft_check {plan_path} --rerun")
    if rec.get("copy") and Path(rec["copy"]).exists():
        problems.append(f"the draft copy still exists ({rec['copy']}) — delete it with draft_check --clean before locking")
    return problems


# ------------------------------------------------------------------ commands


def check(root: Path, cfg: Config, plan: Plan, plan_path: str, log=print) -> tuple[int, list[str]]:
    old = _read_record(root)
    if old and old.get("copy"):
        remove_copy(Path(old["copy"]))
    lessons.ensure(root)
    implemented, reopened = prior_state(root, plan, plan_path)
    todo = targets(plan, implemented, reopened)
    if not todo:
        return 0, ["draft_check: nothing to draft — every task is wave 0 or already implemented"]
    fixes = {t.id for t in todo if t.fix} | reopened
    copy = make_copy(root, cfg, plan)
    log(f"draft_check: copy without tests at {copy}; drafting {len(todo)} task(s) on {cfg['draft_model']}")
    notes, errors = draft_tasks(root, cfg, plan, copy, todo, fixes, log=log)
    notes += errors
    res = run_tests(root, cfg, plan, copy, todo)
    _write_record(root, plan_path, res, test_files(root, cfg, plan), [t.id for t in todo], notes)
    return _summary(res, notes, plan_path)


def rerun(root: Path, cfg: Config, plan: Plan, plan_path: str) -> tuple[int, list[str]]:
    rec = _read_record(root)
    if not rec or not rec.get("copy") or not Path(rec["copy"]).exists():
        return 3, ["draft_check --rerun: no draft copy left — run draft_check without --rerun"]
    copy = Path(rec["copy"])
    implemented, reopened = prior_state(root, plan, plan_path)
    todo = [t for t in targets(plan, implemented, reopened) if t.id in (rec.get("drafted") or [])]
    res = run_tests(root, cfg, plan, copy, todo)
    _write_record(root, plan_path, res, test_files(root, cfg, plan), [t.id for t in todo], rec.get("notes") or [])
    return _summary(res, rec.get("notes") or [], plan_path)


def clean(root: Path) -> tuple[int, list[str]]:
    rec = _read_record(root)
    if not rec or not rec.get("copy"):
        return 0, ["draft_check --clean: no draft copy recorded"]
    copy = Path(rec["copy"])
    gone = not copy.exists()
    remove_copy(copy)
    return 0, [f"draft_check --clean: {'already gone' if gone else 'deleted'} {copy}"]


def _summary(res: DraftResult, notes: list[str], plan_path: str) -> tuple[int, list[str]]:
    lines = list(res.lines) + [f"note: {n}" for n in notes]
    if res.ok:
        lines.append(f"draft_check: ok — every drafted task's tests pass on an implementation that never saw them. "
                     f"Next: draft_check --clean, then lock_tests {plan_path}")
        return 0, lines
    lines.append(
        f"draft_check: {len(res.failures)} task(s) fail on the draft. The draft is at {res.copy}. For each failing "
        "test decide against the spec: a wrong test → fix it in the repo and add a lesson to "
        f"{lessons.LESSONS_REL}; a wrong draft → fix the draft there, by the spec. Then draft_check {plan_path} --rerun."
    )
    return 1, lines


def draft_one(
    root: Path, cfg: Config, plan: Plan, task: Task, save_to: Path, changes_code: bool, log=print, sleep=None
) -> DraftResult:
    """For the orchestrator: one fresh draft of `task` on main as it is, its locked tests run on it.

    The draft's code is saved under `save_to` (the task's logs) and the copy
    is deleted either way.
    """
    copy = make_copy(root, cfg, plan)
    try:
        spent: dict = {}
        notes, errors = draft_tasks(
            root, cfg, plan, copy, [task], {task.id} if changes_code else set(), log=log, sleep=sleep, tokens=spent
        )
        res = run_tests(root, cfg, plan, copy, [task], tests=test_files(root, cfg, plan))
        res.errors = errors
        res.tokens = spent
        res.lines.extend(f"note: {n}" for n in notes + errors)
        save_to.mkdir(parents=True, exist_ok=True)
        for f in task.files:
            src = copy / f
            if src.is_file():
                (save_to / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, save_to / f)
            elif src.is_dir():
                shutil.copytree(src, save_to / f, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
        (save_to / "tests.log").write_text(res.output, encoding="utf-8")
        return res
    finally:
        remove_copy(copy)
