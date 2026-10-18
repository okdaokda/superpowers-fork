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
from .plan import Plan


@dataclass
class VerifyResult:
    ok: bool
    lines: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    tests_per_task: dict[str, int] = field(default_factory=dict)


def outside_plan_tests(root: Path, cfg: Config, plan: Plan) -> list[str]:
    planned = set(plan.all_tests())
    out = []
    for p in gitutil.listed_files(root):
        if p in planned or not p.endswith(".py"):
            continue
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


def merged_tasks(root: Path, plan_path: str) -> set[str]:
    """Tasks that an earlier orchestrate run merged for this plan."""
    import json

    try:
        data = json.loads((root / ".pipeline" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if data.get("plan") != plan_path:
        return set()
    return {tid for tid, t in (data.get("tasks") or {}).items() if t.get("status") == "merged"}


def verify_red(root: Path, cfg: Config, plan: Plan, implemented: set[str] | None = None) -> VerifyResult:
    res = VerifyResult(ok=False)
    implemented = implemented or set()
    outside = outside_plan_tests(root, cfg, plan)
    all_tests = plan.all_tests() + outside
    adapter = adapters.get(cfg["runner"])
    report = adapter.run_detailed(cfg["test_cmd"], all_tests, root=root, cwd=root, timeout=cfg["test_timeout"])

    if report.fatal:
        res.violations.append(report.fatal)
        return res
    for f, why in sorted(report.collection_errors.items()):
        res.violations.append(f"{f}: does not import/collect — {why}")

    by_file = report.by_file()
    red_ex = cfg["red_exceptions"]
    for task in plan.tasks:
        count = 0
        for f in task.tests:
            cases = by_file.get(f, [])
            if not cases and f not in report.collection_errors:
                res.violations.append(f"task {task.id}: {f} contributed no tests")
            for c in cases:
                count += 1
                where = f"task {task.id} (wave {task.wave}): {c.file}::{c.name}"
                if task.wave == 0 or task.id in implemented:
                    if c.outcome != PASSED:
                        why = "wave 0 is written in full" if task.wave == 0 else "this task was already merged"
                        res.violations.append(f"{where} — {why}, its tests must pass; got {c.outcome}: {c.message}")
                elif c.outcome == PASSED:
                    res.violations.append(f"{where} — passes against the stub, so it does not constrain the behavior; tighten the test")
                elif c.outcome == SKIPPED:
                    res.violations.append(f"{where} — skipped ({c.message}); a skipped test proves nothing")
                elif not _is_red(c, red_ex):
                    kind = c.exc_type or "an assertion"
                    phase = f" in {c.phase}" if c.phase != "call" else ""
                    res.violations.append(
                        f"{where} — fails with {kind}{phase}, not {'/'.join(red_ex)}; it would stay red however good the code is: {c.message}"
                    )
        res.tests_per_task[task.id] = count
        note = " — already merged, expected green" if task.id in implemented and task.wave else ""
        res.lines.append(f"task {task.id} (wave {task.wave}): {count} test(s){note}")

    for f in outside:
        for c in by_file.get(f, []):
            if c.outcome not in (PASSED, SKIPPED):
                res.violations.append(f"outside the plan: {c.file}::{c.name} — existing tests must pass before the lock; got {c.outcome}: {c.message}")
    if outside:
        res.lines.append(f"outside the plan: {len(outside)} file(s)")

    res.ok = not res.violations
    return res
