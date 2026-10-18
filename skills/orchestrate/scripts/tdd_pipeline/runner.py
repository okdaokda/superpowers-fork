"""Run the project's test command with placeholders expanded."""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class CmdResult:
    rc: int
    output: str
    timed_out: bool = False


def expand(template: str, *, tests: list[str] | None = None, root: Path, worktree: Path | None = None, task_id: str = "") -> str:
    values = {
        "tests": " ".join(shlex.quote(t) for t in (tests or [])),
        "root": shlex.quote(str(root)),
        "worktree": shlex.quote(str(worktree or root)),
        "id": shlex.quote(task_id),
    }
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", v)
    return out


def run_shell(cmd: str, cwd: Path, timeout: int, env: dict[str, str] | None = None) -> CmdResult:
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    try:
        proc = subprocess.run(
            ["bash", "-c", cmd],
            cwd=cwd,
            env=full_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout or None,
        )
    except subprocess.TimeoutExpired as e:
        text = (e.stdout or b"").decode(errors="replace")
        return CmdResult(rc=124, output=text + f"\n[tdd-pipeline] timed out after {timeout}s: {cmd}\n", timed_out=True)
    return CmdResult(rc=proc.returncode, output=proc.stdout.decode(errors="replace"))


def tail(text: str, lines: int) -> str:
    parts = text.rstrip("\n").splitlines()
    return "\n".join(parts[-lines:]) if lines else text


def task_env(cfg, task_id: str, port: int, worktree: Path) -> dict[str, str]:
    """TDD_TASK_ID, TDD_PORT and pipeline.yaml `env` with {id}/{port}/{worktree} filled in."""
    env = {"TDD_TASK_ID": task_id, "TDD_PORT": str(port)}
    for k, v in cfg["env"].items():
        env[str(k)] = str(v).replace("{id}", task_id).replace("{port}", str(port)).replace("{worktree}", str(worktree))
    return env
