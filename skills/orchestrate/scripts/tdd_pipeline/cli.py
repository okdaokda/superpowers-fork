"""Command dispatch for bin/<command>.

Exit codes, shared by every command:
  0  check passed / action done
  1  check failed (the output lists why)
  2  usage or configuration error
  3  something the command needs is missing (no lock, no plan, ...)
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import config as config_mod
from . import plan as plan_mod


def _err(msg: str) -> None:
    print(msg, file=sys.stderr)


def cmd_plan_check(args: list[str]) -> int:
    if len(args) != 1:
        _err("usage: plan_check PLAN_JSON")
        return 2
    root = config_mod.repo_root()
    cfg = config_mod.load(root, required=False)
    try:
        plan = plan_mod.load(Path(args[0]), root=root, shared_files=cfg["shared_files"])
    except plan_mod.PlanError as e:
        print(f"plan_check: {len(e.errors)} problem(s)")
        for line in e.errors:
            print(f"  - {line}")
        return 1
    waves = plan.waves()
    per_wave = ", ".join(f"wave {w}: {len(plan.tasks_in(w))}" for w in waves)
    print(f"plan_check: ok — {len(plan.tasks)} tasks ({per_wave})")
    return 0


def cmd_pipeline_init(args: list[str]) -> int:
    from . import init as init_mod

    if args:
        _err("usage: pipeline_init")
        return 2
    root = config_mod.repo_root()
    try:
        lines = init_mod.run(root)
    except init_mod.InitError as e:
        _err(f"pipeline_init: {e}")
        return 2
    for line in lines:
        print(line)
    return 0


def _load_plan(root: Path, cfg, arg: str):
    """(plan, repo-relative plan path) or raise PlanError."""
    p = Path(arg)
    abs_p = (p if p.is_absolute() else Path.cwd() / p).resolve()
    try:
        rel = abs_p.relative_to(root).as_posix()
    except ValueError:
        raise plan_mod.PlanError([f"{arg}: the plan must live inside the repository ({root})"])
    return plan_mod.load(abs_p, root=root, shared_files=cfg["shared_files"]), rel


def _print_plan_errors(cmd: str, e: plan_mod.PlanError) -> int:
    print(f"{cmd}: the plan does not pass plan_check:")
    for line in e.errors:
        print(f"  - {line}")
    return 1


def cmd_verify_red(args: list[str]) -> int:
    from .verify import prior_state, verify_red

    if len(args) != 1:
        _err("usage: verify_red PLAN_JSON")
        return 2
    root = config_mod.repo_root()
    cfg = config_mod.load(root)
    try:
        plan, rel = _load_plan(root, cfg, args[0])
    except plan_mod.PlanError as e:
        return _print_plan_errors("verify_red", e)
    res = verify_red(root, cfg, plan, *prior_state(root, plan, rel))
    for line in res.lines:
        print(line)
    if res.ok:
        print("verify_red: ok — wave 0 and merged tasks green, every other test red from a stub")
        return 0
    print(f"verify_red: {len(res.violations)} problem(s):")
    for v in res.violations:
        print(f"  - {v}")
    return 1


def cmd_lock_tests(args: list[str]) -> int:
    from . import lock

    if len(args) != 1:
        _err("usage: lock_tests PLAN_JSON")
        return 2
    root = config_mod.repo_root()
    cfg = config_mod.load(root)
    try:
        plan, rel = _load_plan(root, cfg, args[0])
    except plan_mod.PlanError as e:
        return _print_plan_errors("lock_tests", e)
    rc, lines = lock.lock_tests(root, cfg, plan, rel)
    print("\n".join(lines))
    return rc


def cmd_draft_check(args: list[str]) -> int:
    from . import draft

    root = config_mod.repo_root()
    if args == ["--clean"]:
        rc, lines = draft.clean(root)
        print("\n".join(lines))
        return rc
    if len(args) not in (1, 2) or (len(args) == 2 and args[1] != "--rerun") or args[0].startswith("-"):
        _err("usage: draft_check PLAN_JSON [--rerun] | draft_check --clean")
        return 2
    cfg = config_mod.load(root)
    try:
        plan, rel = _load_plan(root, cfg, args[0])
    except plan_mod.PlanError as e:
        return _print_plan_errors("draft_check", e)
    if len(args) == 2:
        rc, lines = draft.rerun(root, cfg, plan, rel)
    else:
        rc, lines = draft.check(root, cfg, plan, rel, log=lambda m: print(m, flush=True))
    print("\n".join(lines))
    return rc


def cmd_lock_fix_tasks(args: list[str]) -> int:
    from . import fixtasks

    smoke = "--smoke" in args
    args = [a for a in args if a != "--smoke"]
    if len(args) != 1:
        _err("usage: lock_fix_tasks [--smoke] PLAN_JSON")
        return 2
    root = config_mod.repo_root()
    cfg = config_mod.load(root)
    try:
        plan, rel = _load_plan(root, cfg, args[0])
    except plan_mod.PlanError as e:
        return _print_plan_errors("lock_fix_tasks", e)
    rc, lines = fixtasks.lock_fix_tasks(root, cfg, plan, rel, smoke=smoke)
    print("\n".join(lines))
    return rc


def cmd_check_lock(args: list[str]) -> int:
    from . import lock

    ref = "HEAD"
    if args[:1] == ["--ref"] and len(args) == 2:
        ref = args[1]
    elif args:
        _err("usage: check_lock [--ref REF]")
        return 2
    rc, lines = lock.check_lock(config_mod.repo_root(), ref)
    print("\n".join(lines))
    return rc


def cmd_final_verify(args: list[str]) -> int:
    from .final import final_verify

    if args:
        _err("usage: final_verify")
        return 2
    root = config_mod.repo_root()
    rc, lines = final_verify(root, config_mod.load(root))
    print("\n".join(lines))
    return rc


def cmd_unlock_tests(args: list[str]) -> int:
    from . import lock

    if args:
        _err("usage: unlock_tests")
        return 2
    rc, lines = lock.unlock_tests(config_mod.repo_root())
    print("\n".join(lines))
    return rc


def cmd_worker_settings(args: list[str]) -> int:
    """Internal: (re)write .pipeline/worker-settings.json, print its path."""
    from . import worker

    if args:
        _err("usage: worker_settings")
        return 2
    print(worker.write_worker_settings(config_mod.repo_root()))
    return 0


def cmd_orchestrate(args: list[str]) -> int:
    from . import lock
    from .orchestrator import Orchestrator

    if args:
        _err("usage: orchestrate   (the plan comes from the lock)")
        return 2
    root = config_mod.repo_root()
    cfg = config_mod.load(root)
    manifest = lock.locked_manifest(root)
    if not manifest:
        _err("orchestrate: no tests-locked tag with a .tests.lock — run write-tests (lock_tests) first")
        return 3
    try:
        plan, rel = _load_plan(root, cfg, str(root / manifest["plan"]))
    except plan_mod.PlanError as e:
        _print_plan_errors("orchestrate", e)
        return 2
    return Orchestrator(root, cfg, plan, rel, out=lambda m: print(m, flush=True)).run()


def cmd_hack_scan(args: list[str]) -> int:
    from . import hackscan

    if args:
        _err("usage: hack_scan")
        return 2
    root = config_mod.repo_root()
    try:
        findings = hackscan.scan(root, config_mod.load(root))
    except RuntimeError as e:
        _err(f"hack_scan: {e}")
        return 3
    print(f"hack_scan: {len(findings)} lead(s) in the pipeline's diff (from its first lock; production files only) — leads, not verdicts")
    for f in findings:
        print("  " + f.render())
    print("\n".join(hackscan.test_fixes(root)))
    return 0


def cmd_close_pipeline(args: list[str]) -> int:
    from .final import close_pipeline

    if args not in ([], ["--skip-smoke"]):
        _err("usage: close_pipeline [--skip-smoke]")
        return 2
    root = config_mod.repo_root()
    rc, lines = close_pipeline(root, config_mod.load(root), skip_smoke=bool(args))
    print("\n".join(lines))
    return rc


def cmd_approve_commit(args: list[str]) -> int:
    from . import lock

    if len(args) != 1:
        _err("usage: approve_commit COMMIT")
        return 2
    rc, lines = lock.approve_commit(config_mod.repo_root(), args[0])
    print("\n".join(lines))
    return rc


COMMANDS = {
    "approve_commit": cmd_approve_commit,
    "close_pipeline": cmd_close_pipeline,
    "hack_scan": cmd_hack_scan,
    "orchestrate": cmd_orchestrate,
    "worker_settings": cmd_worker_settings,
    "plan_check": cmd_plan_check,
    "pipeline_init": cmd_pipeline_init,
    "verify_red": cmd_verify_red,
    "lock_tests": cmd_lock_tests,
    "lock_fix_tasks": cmd_lock_fix_tasks,
    "check_lock": cmd_check_lock,
    "draft_check": cmd_draft_check,
    "final_verify": cmd_final_verify,
    "unlock_tests": cmd_unlock_tests,
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        _err(f"usage: <command> [args]; commands: {', '.join(sorted(COMMANDS))}")
        return 2
    try:
        return COMMANDS[argv[0]](argv[1:])
    except config_mod.ConfigError as e:
        _err(f"{argv[0]}: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
