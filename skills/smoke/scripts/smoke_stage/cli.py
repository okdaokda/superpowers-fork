"""Entry point: python -m smoke_stage.cli COMMAND [ARGS]. Called by bin/<command>."""

from __future__ import annotations

import sys

from . import config as config_mod
from . import init, lock, preflight, run


def _cfg():
    return config_mod.load(config_mod.repo_root())


def _emit(rc_lines) -> int:
    rc, lines = rc_lines
    for line in lines:
        print(line)
    return rc


COMMANDS = {
    "smoke_init": lambda: _emit(init.smoke_init(config_mod.repo_root())),
    "smoke_lock": lambda: _emit(lock.smoke_lock(_cfg())),
    "smoke_preflight": lambda: _emit(preflight.preflight(_cfg())[:2]),
    "smoke_run": lambda: _emit(run.smoke_run(_cfg())),
    "smoke_approve": lambda: _emit(lock.smoke_approve(_cfg())),
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(f"usage: <command>; commands: {', '.join(sorted(COMMANDS))}", file=sys.stderr)
        return 2
    if len(argv) > 1:
        print(f"{argv[0]}: takes no arguments", file=sys.stderr)
        return 2
    try:
        return COMMANDS[argv[0]]()
    except config_mod.ConfigError as e:
        print(f"{argv[0]}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
