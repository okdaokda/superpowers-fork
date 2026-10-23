"""git and shell helpers for the smoke stage."""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path


def git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, check=check, capture_output=True, text=True)


def git_out(root: Path, *args: str) -> str:
    res = git(root, *args, check=False)
    return res.stdout.strip() if res.returncode == 0 else ""


def is_tracked(root: Path, rel: str) -> bool:
    return git(root, "ls-files", "--error-unmatch", "--", rel, check=False).returncode == 0


def is_ignored(root: Path, rel: str) -> bool:
    return git(root, "check-ignore", "-q", "--no-index", "--", rel, check=False).returncode == 0


def files_under(root: Path, d: str) -> list[str]:
    """Tracked and untracked-but-not-ignored files under directory `d`."""
    out = git_out(root, "ls-files", "--cached", "--others", "--exclude-standard", "--", d)
    return sorted({p for p in out.splitlines() if p and (root / p).is_file()})


@dataclass
class CmdResult:
    rc: int
    output: str
    timed_out: bool = False


def expand(template: str, root: Path, tests: list[str] | None = None) -> str:
    out = template.replace("{root}", shlex.quote(str(root)))
    if tests is not None:
        out = out.replace("{tests}", " ".join(shlex.quote(t) for t in tests))
    return out


def run_shell(cmd: str, cwd: Path, timeout: int, env: dict[str, str]) -> CmdResult:
    """Run in its own process group, so a timeout kills what it started too."""
    proc = subprocess.Popen(["bash", "-c", cmd], cwd=cwd, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout or None)
    except subprocess.TimeoutExpired:
        kill_group(proc)
        out, _ = proc.communicate()
        return CmdResult(124, (out or b"").decode(errors="replace") + f"\n[smoke] timed out after {timeout}s\n", True)
    return CmdResult(proc.returncode, (out or b"").decode(errors="replace"))


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def kill_group(proc: subprocess.Popen, grace: float = 10) -> None:
    """SIGTERM the whole group, give it `grace` seconds to exit, then SIGKILL
    whatever is left — the shell may be gone while the app it started is not."""
    import signal
    import time

    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        proc.poll()
        if not group_alive(proc.pid):
            break
        time.sleep(0.1)
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


def tail(text: str, lines: int = 40) -> str:
    return "\n".join(text.rstrip("\n").splitlines()[-lines:])
