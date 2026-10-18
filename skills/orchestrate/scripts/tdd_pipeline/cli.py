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


COMMANDS = {
    "plan_check": cmd_plan_check,
    "pipeline_init": cmd_pipeline_init,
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
