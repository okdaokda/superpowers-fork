"""Launching one worker turn: `claude -p` (or the configured worker_cmd).

This module holds the parts of a worker launch that don't depend on the
orchestration loop, so they can be tested on their own.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

WORKER_SETTINGS_REL = ".pipeline/worker-settings.json"
LOGS_REL = ".pipeline/logs"
WORKER_ENV_FLAG = "TDD_PIPELINE_WORKER"
# Which kind of `claude -p` session this is; the fake worker in the
# pipeline's own tests behaves by it. worker / escalation / draft / test_fix.
ROLE_ENV = "TDD_ROLE"

# A throttled or overloaded API never counts as a failed attempt: the worker
# didn't get to try. It is recognized only from service fields of the
# `claude -p` result and from the process's stderr — never from the result
# text, which is the worker's own words and routinely quotes test output.
# Tests in a project that fakes an HTTP client will say "429 rate limit" on
# purpose; reading that as a real limit would park a working task forever.
RATE_LIMIT_STATUSES = {429, 529}
RATE_LIMIT_ERROR_TYPES = {"rate_limit_error", "overloaded_error"}
RATE_LIMIT_STDERR_RE = re.compile(
    r"rate[ _-]?limit|\b429\b|overloaded|\b529\b|usage limit|too many requests",
    re.I,
)


def _service_says_rate_limited(data: dict) -> bool:
    status = data.get("api_error_status")
    try:
        if int(status) in RATE_LIMIT_STATUSES:
            return True
    except (TypeError, ValueError):
        pass
    err = data.get("error")
    err_type = err.get("type") if isinstance(err, dict) else err
    return isinstance(err_type, str) and err_type in RATE_LIMIT_ERROR_TYPES


@dataclass
class Turn:
    """One worker invocation and what came back."""

    rc: int = 0
    is_error: bool = False
    rate_limited: bool = False
    timed_out: bool = False
    session_id: str = ""
    result: str = ""
    stderr: str = ""
    raw: str = ""
    tokens: dict = field(default_factory=lambda: {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "cost_usd": 0.0})
    duration_s: float = 0.0

    def line(self, key: str) -> str:
        """Last `KEY: value` line of the worker's final message."""
        found = ""
        for ln in self.result.splitlines():
            m = re.match(rf"^\s*\**{key}\**\s*:\s*(.+)$", ln, re.I)
            if m:
                found = m.group(1).strip()
        return found


def parse_output(stdout: str, stderr: str, rc: int) -> Turn:
    """Read `claude -p --output-format json` output (one JSON object)."""
    t = Turn(rc=rc, stderr=stderr, raw=stdout)
    data = None
    for chunk in (stdout.strip(), stdout.strip().splitlines()[-1] if stdout.strip() else ""):
        try:
            data = json.loads(chunk)
            break
        except ValueError:
            continue
    if isinstance(data, list):  # stream-style array: take the result event
        data = next((e for e in reversed(data) if isinstance(e, dict) and e.get("type") == "result"), None)
    if not isinstance(data, dict):
        t.is_error = True
        t.result = stdout.strip()[-2000:]
    else:
        t.is_error = bool(data.get("is_error")) or data.get("subtype") not in (None, "success")
        t.result = str(data.get("result") or "")
        t.session_id = str(data.get("session_id") or "")
        usage = data.get("usage") or {}
        t.tokens = {
            "input": int(usage.get("input_tokens") or 0),
            "output": int(usage.get("output_tokens") or 0),
            "cache_read": int(usage.get("cache_read_input_tokens") or 0),
            "cache_creation": int(usage.get("cache_creation_input_tokens") or 0),
            "cost_usd": float(data.get("total_cost_usd") or 0.0),
        }
        t.rate_limited = t.is_error and _service_says_rate_limited(data)
    if rc != 0:
        t.is_error = True
    if t.is_error and not t.rate_limited:
        t.rate_limited = bool(RATE_LIMIT_STDERR_RE.search(stderr))
    return t


def test_tool_rules(test_command: str) -> list[str]:
    """Allow rules for the worker's one shell command: its own task's tests.

    Exactly that command (optionally with `2>&1`); `| tail` and the like need
    no rule, being read-only, and Claude Code checks each part of a pipeline
    separately. Nothing broader: other tests, other flags, or other programs
    stay denied — the guard hook and check_lock still back this up.
    """
    return [f"Bash({test_command})", f"Bash({test_command} 2>&1)"]


def build_command(
    cfg, *, model: str, session: str, settings_path: Path, test_command: str | None, add_dirs: list[Path]
) -> list[str]:
    """`claude -p` for one turn. test_command None: no shell at all (draft, test fixer)."""
    if cfg["worker_cmd"] is not None:
        wc = cfg["worker_cmd"]
        return list(wc) if isinstance(wc, list) else shlex.split(wc)
    tools = list(cfg["worker_allowed_tools"]) + (test_tool_rules(test_command) if test_command else [])
    cmd = [
        "claude", "-p",
        "--model", model,
        "--output-format", "json",
        "--settings", str(settings_path),
        "--permission-mode", "acceptEdits",
        "--allowedTools", *tools,
    ]
    for d in add_dirs:
        cmd += ["--add-dir", str(d)]
    if session:
        cmd += ["--resume", session]
    return cmd


def run_turn(
    cmd: list[str], prompt: str, cwd: Path, env: dict, timeout: int, role: str = "worker", add_dirs: list[Path] | None = None
) -> Turn:
    """One `claude -p` call. Every role but the test fixer runs as a guarded worker:
    the fixer's whole job is editing tests, which the guard hook would block;
    the script checks its diff instead."""
    full_env = dict(os.environ)
    full_env.update(env)
    full_env[ROLE_ENV] = role
    # What the session may read besides its cwd, for the pipeline's own tests
    # (a worker_cmd stand-in can't see the --add-dir flags).
    full_env["TDD_ADD_DIRS"] = os.pathsep.join(str(d) for d in (add_dirs or []))
    if role == "test_fix":
        full_env.pop(WORKER_ENV_FLAG, None)
    else:
        full_env[WORKER_ENV_FLAG] = "1"
    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, input=prompt.encode(), cwd=cwd, env=full_env, capture_output=True, timeout=timeout or None
        )
    except subprocess.TimeoutExpired as e:
        t = Turn(rc=124, is_error=True, timed_out=True, stderr=(e.stderr or b"").decode(errors="replace"))
        t.result = f"worker timed out after {timeout}s"
        t.duration_s = time.monotonic() - start
        return t
    except FileNotFoundError as e:
        return Turn(rc=127, is_error=True, result=f"worker command not found: {e}")
    t = parse_output(proc.stdout.decode(errors="replace"), proc.stderr.decode(errors="replace"), proc.returncode)
    t.duration_s = time.monotonic() - start
    return t


def task_brief(task, plan, test_command: str) -> str:
    return (
        f"You are implementing one task of a larger plan, in a git worktree that is yours alone (the current directory).\n\n"
        f"Task {task.id}: {task.desc}\n\n"
        f"Spec: {plan.spec}\nPlan: {plan.plan} (your task is the section for Task {task.id}; read its Interfaces block)\n"
        f"Files you may change: {', '.join(task.files)}\n"
        f"Tests that decide when you are done: {', '.join(task.tests)}\n"
        f"Run them with exactly this command — it is the one shell command you are allowed (piping it to tail or "
        f"head is fine; other commands, other tests or extra flags are denied):\n    {test_command}\n\n"
        "How this works: after your turn a script runs those tests; when they pass, your branch is checked and merged. "
        "The tests are locked — edits to them, to test config or to dependency files are blocked, and a branch that "
        "changes them is rejected. Changes outside your files are rejected too. The environment is already set up; "
        "do not install packages. Write the real implementation the spec describes: hardcoded expected values, "
        "special cases for test inputs, or swallowed exceptions are looked for in review and the branch is thrown out.\n"
    )


ENDING = (
    "\nEnd your reply with one line `TRIED: <what you changed and why, under 30 words>`. If you are convinced a test "
    "contradicts the spec, add `TEST-DOUBT: <test name> — <why>` instead of working around it.\n"
)


def first_prompt(task, plan, test_command: str, tail: str, digest: list[str], note: str = "") -> str:
    p = task_brief(task, plan, test_command)
    if note:
        p += f"\n{note}\n"
    if digest:
        p += "\nAn earlier session already tried this task; its tests still failed after each attempt:\n"
        p += "".join(f"- {d}\n" for d in digest)
        p += "Don't repeat those approaches without a reason.\n"
    p += f"\nCurrent output of the task's tests:\n```\n{tail}\n```\n" + ENDING
    return p


def resume_prompt(tail: str) -> str:
    return f"The tests still fail. Latest output:\n```\n{tail}\n```\nContinue.\n" + ENDING


def escalation_prompt(task, plan, test_command: str, tail: str, digest: list[str], log_dir: Path, note: str = "") -> str:
    p = task_brief(task, plan, test_command)
    p += (
        f"\nA cheaper model tried this task {len(digest)} times and its tests still fail. The log of every attempt "
        f"(prompt, worker output, test output) is in {log_dir}. Read them before changing anything, and work out "
        "whether the failure is in the implementation or in a test that contradicts the spec.\n"
        "Their summaries:\n" + "".join(f"- {d}\n" for d in digest)
    )
    if note:
        p += f"\n{note}\n"
    p += f"\nCurrent output of the task's tests:\n```\n{tail}\n```\n"
    p += ENDING + (
        "Also end with one line `HYPOTHESIS: code — <why>` or `HYPOTHESIS: test — <which test, why>` saying where "
        "you think the problem lies if the tests still fail after your change.\n"
    )
    return p


def _enabled_plugins(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    plugins = data.get("enabledPlugins") if isinstance(data, dict) else None
    if not isinstance(plugins, dict):
        return []
    return [name for name, on in plugins.items() if on]


def deny_read_rules(dirs: list[Path]) -> list[str]:
    """Deny rules closing whole directories to Read — and so to Glob and Grep,
    which Claude Code checks against Read rules. `//` makes the path absolute
    (a single leading slash would be relative to the settings file). Deny wins
    over allow rules and over --add-dir."""
    rules = []
    for d in dirs:
        a = str(Path(d).resolve()).rstrip("/")
        rules += [f"Read(/{a})", f"Read(/{a}/**)"]
    return rules


def deny_edit_rules(dirs: list[Path]) -> list[str]:
    """Deny rules closing directories to Edit — which Claude Code applies to every file-writing tool."""
    rules = []
    for d in dirs:
        a = str(Path(d).resolve()).rstrip("/")
        rules += [f"Edit(/{a})", f"Edit(/{a}/**)"]
    return rules


def smoke_deny_rules(root: Path) -> list[str]:
    """Close the smoke scenarios, the smoke env file and session files to Read —
    in the main checkout and in every worktree under it. A worker that saw the
    scenario would fit its code to it instead of to the spec; the env file and
    sessions are secrets no model needs. Nothing without a smoke.yaml."""
    from .config import smoke_dir

    d = smoke_dir(root)
    if not d:
        return []
    a = str(Path(root).resolve()).rstrip("/")
    return [f"Read(/{a}/{d.rstrip('/')})", f"Read(/{a}/{d}**)", f"Read(/{a}/**/{d}**)",
            f"Read(/{a}/**/.env.smoke)", f"Read(/{a}/**/*.session)"]


def worker_settings(root: Path, home: Path | None = None, deny_read: list[Path] | None = None) -> dict:
    """Settings passed to every worker with --settings.

    Turns off every plugin enabled at user, project or local scope. A worker
    gets one narrow job from its prompt; plugin bootstraps (Superpowers'
    using-superpowers first of all) would load into each `claude -p` session,
    cost tokens on every turn, and push the worker toward brainstorming and
    planning workflows it must not run. Hooks stay on — the project's guard
    hook is what keeps the worker out of the tests — which is why this is
    done with settings and not with --bare (that drops hooks too).

    Flag settings outrank user/project/local, so `false` here wins.

    With a smoke.yaml, the smoke scenarios and secrets are closed too
    (smoke_deny_rules).

    The main checkout's .pipeline/logs is closed to reading (deny_read
    defaults to it): it holds the drafts of independent implementations,
    other tasks' attempts and the strong model's notes — a worker that read
    the draft would copy it instead of implementing the spec. Roles that need
    a task's logs (escalation, test fixer) get a copy outside the repository.
    """
    home = home or Path.home()
    sources = [
        home / ".claude" / "settings.json",
        home / ".claude" / "settings.local.json",
        root / ".claude" / "settings.json",
        root / ".claude" / "settings.local.json",
    ]
    names = sorted({n for src in sources for n in _enabled_plugins(src)})
    deny = deny_read_rules([root / LOGS_REL] if deny_read is None else deny_read) + smoke_deny_rules(root)
    return {"enabledPlugins": {n: False for n in names}, "permissions": {"deny": deny}}


def write_worker_settings(root: Path, home: Path | None = None) -> Path:
    path = root / WORKER_SETTINGS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(worker_settings(root, home), indent=2) + "\n", encoding="utf-8")
    return path


def copy_logs(src: Path, dst: Path, include_drafts: bool = False) -> Path:
    """Refresh a copy of a task's logs outside the repository, for --add-dir.

    Drafts stay out unless asked for: an escalating model that saw an
    independent draft would copy it rather than fix the worker's code.
    """
    import shutil

    target = dst / "logs"
    if target.exists():
        shutil.rmtree(target)
    skip = ["setup.done"] + ([] if include_drafts else ["draft-*"])
    shutil.copytree(src, target, ignore=shutil.ignore_patterns(*skip))
    return target
