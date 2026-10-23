"""verify_red: prove the locked-to-be tests fail for the right reason.

Rules, per test:
  wave 0 task         must pass — wave 0 is written in full;
  already merged      must pass too: a task merged in an earlier run (per
                      .pipeline/report.json for this plan) is implemented. This
                      is what lets the tests be fixed and relocked mid-plan.
                      It can't be gamed: marking an unimplemented task merged
                      makes its tests fail against the stub, and unmarking an
                      implemented one makes them pass where red is required;
  wave 1+ task        must fail with one of red_exceptions (from a stub), in
                      the test body or its setup. Passing, skipped, xfail, or
                      failing with anything else is a violation: a test that
                      is green against a stub constrains nothing, and one
                      that fails for another reason stays red however good
                      the implementation is;
  outside the plan    existing tests under test_dirs must pass (skips are
                      allowed: they are the project's own business), so a
                      later regression check has a clean baseline.
Every plan test file must import and contribute at least one test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import adapters, gitutil, paths
from .adapters.base import ERROR, FAILED, PASSED, SKIPPED
from .config import Config
from .config import smoke_dir as config_smoke_dir
from .plan import Plan


@dataclass
class VerifyResult:
    ok: bool
    lines: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    tests_per_task: dict[str, int] = field(default_factory=dict)
    # Whose tests each violation is about: a task id, or "" for tests outside
    # the plan and failures of the run as a whole. The test fixer is judged by
    # this: problems in other tasks' tests mean its change broke them.
    owners: dict[str, set[str]] = field(default_factory=dict)

    def violation(self, owner: str, text: str) -> None:
        self.violations.append(text)
        self.owners.setdefault(owner, set()).add(text)


def outside_plan_tests(root: Path, cfg: Config, plan: Plan) -> list[str]:
    """Test files under test_dirs that no task owns (`root`: the tree to look in)."""
    planned = set(plan.all_tests())
    smoke = config_smoke_dir(root)
    out = []
    for p in gitutil.listed_files(root):
        if p in planned or not p.endswith(".py"):
            continue
        if smoke and p.startswith(smoke):
            continue  # smoke scenarios run only in smoke_run, against the real app
        if not any(p.startswith(d.rstrip("/") + "/") for d in cfg["test_dirs"]):
            continue
        base = p.rsplit("/", 1)[-1]
        if base == "conftest.py" or not paths.matches_any(cfg["test_patterns"], p):
            continue
        out.append(p)
    return out


def _is_red(case, red_exceptions: list[str]) -> bool:
    if case.outcome not in (FAILED, ERROR) or case.phase == "teardown":
        return False
    wanted = {e.rsplit(".", 1)[-1] for e in red_exceptions}
    return case.exc_type in wanted


def prior_state(root: Path, plan: Plan, plan_path: str) -> tuple[set[str], set[str]]:
    """(implemented, reopened) from an earlier orchestrate run of this plan.

    implemented — merged, and its test files unchanged since the lock it was
                  merged under: its tests must pass now;
    reopened    — merged, but a test file changed since (a test fixed or
                  extended after unlock_tests): at least one must fail, or
                  nothing shows the change is needed.
    """
    import json

    try:
        data = json.loads((root / ".pipeline" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set(), set()
    if data.get("plan") != plan_path:
        return set(), set()
    lock_commit = data.get("lock_commit", "")
    implemented, reopened = set(), set()
    for t in plan.tasks:
        if ((data.get("tasks") or {}).get(t.id) or {}).get("status") != "merged":
            continue
        unchanged = bool(lock_commit) and gitutil.ok(root, "diff", "--quiet", lock_commit, "--", *t.tests)
        (implemented if unchanged else reopened).add(t.id)
    return implemented, reopened


def verify_red(
    root: Path,
    cfg: Config,
    plan: Plan,
    implemented: set[str] | None = None,
    reopened: set[str] | None = None,
    cwd: Path | None = None,
    env: dict | None = None,
) -> VerifyResult:
    """cwd: run in a worktree of root instead of root itself (the test fixer's)."""
    res = VerifyResult(ok=False)
    where_run = cwd or root
    implemented = implemented or set()
    # Tests that run against real code, not a stub: they only have to show
    # the change is needed — at least one fails, for whatever reason.
    must_fail = (reopened or set()) | {t.id for t in plan.tasks if t.fix and t.id not in implemented}
    outside = outside_plan_tests(where_run, cfg, plan)
    all_tests = plan.all_tests() + outside
    adapter = adapters.get(cfg["runner"])
    report = adapter.run_detailed(cfg["test_cmd"], all_tests, root=root, cwd=where_run, timeout=cfg["test_timeout"], env=env)

    if report.fatal:
        res.violation("", report.fatal)
        return res
    owner_of = {p: t.id for t in plan.tasks for p in t.tests}
    for f, why in sorted(report.collection_errors.items()):
        res.violation(owner_of.get(f, ""), f"{f}: does not import/collect — {why}")

    by_file = report.by_file()
    red_ex = cfg["red_exceptions"]
    for task in plan.tasks:
        count = 0
        failing = 0
        for f in task.tests:
            cases = by_file.get(f, [])
            if not cases and f not in report.collection_errors:
                res.violation(task.id, f"task {task.id}: {f} contributed no tests")
            for c in cases:
                count += 1
                where = f"task {task.id} (wave {task.wave}): {c.file}::{c.name}"
                if task.id in must_fail:
                    if c.outcome == SKIPPED:
                        res.violation(task.id, f"{where} — skipped ({c.message}); a skipped test proves nothing")
                    elif c.outcome in (FAILED, ERROR) and c.phase != "teardown":
                        failing += 1
                elif task.wave == 0 or task.id in implemented:
                    if c.outcome != PASSED:
                        why = "wave 0 is written in full" if task.wave == 0 else "this task was already merged"
                        res.violation(task.id, f"{where} — {why}, its tests must pass; got {c.outcome}: {c.message}")
                elif c.outcome == PASSED:
                    res.violation(task.id, f"{where} — passes against the stub, so it does not constrain the behavior; tighten the test")
                elif c.outcome == SKIPPED:
                    res.violation(task.id, f"{where} — skipped ({c.message}); a skipped test proves nothing")
                elif not _is_red(c, red_ex):
                    kind = c.exc_type or "an assertion"
                    phase = f" in {c.phase}" if c.phase != "call" else ""
                    res.violation(
                        task.id,
                        f"{where} — fails with {kind}{phase}, not {'/'.join(red_ex)}; it would stay red however good the code is: {c.message}"
                    )
        if task.id in must_fail and count and not failing:
            kind = "fix task" if task.fix else "reopened task (its tests changed since it merged)"
            res.violation(
                task.id,
                f"task {task.id}: {kind}, but none of its tests fails against the current code — nothing shows the change is needed"
            )
        res.tests_per_task[task.id] = count
        if task.id in must_fail:
            note = f" — {'fix' if task.fix else 'reopened'}: {failing} failing against the current code"
        elif task.id in implemented and task.wave:
            note = " — already merged, expected green"
        else:
            note = ""
        res.lines.append(f"task {task.id} (wave {task.wave}): {count} test(s){note}")

    for f in outside:
        for c in by_file.get(f, []):
            if c.outcome not in (PASSED, SKIPPED):
                res.violation("", f"outside the plan: {c.file}::{c.name} — existing tests must pass before the lock; got {c.outcome}: {c.message}")
    if outside:
        res.lines.append(f"outside the plan: {len(outside)} file(s)")

    res.ok = not res.violations
    return res
