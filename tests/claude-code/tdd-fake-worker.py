"""Fake `claude -p` for orchestrator tests: behaves as a scenario file says.

Usage (as pipeline.yaml worker_cmd): python3 tdd-fake-worker.py SCENARIO.json

The orchestrator runs it in the task's worktree with the prompt on stdin and
TDD_TASK_ID / TDD_ITERATION / TDD_MODEL / TDD_SESSION / TDD_ESCALATION /
TDD_PORT in the environment. It prints a result object shaped like
`claude -p --output-format json`.

Scenario, per task id (all keys optional):
  "solve_at": N            write `files` on the N-th counted call (default 1)
  "files": {path: text}    the "implementation"
  "requires": {path: s}    only solve if <path> in the worktree contains s
  "never": true            never solve
  "extra": {path: text}    also write these (tampering, out-of-scope edits)
  "rate_limited_calls": K  first K calls answer with api_error_status 429
  "noise_at": N            on counted call N, answer with "429 rate limit" in the
                           result text only (no service field); optional
                           "noise_file": {path: text} written first (e.g. code
                           that makes the tests print it), "noise_is_error": true
  "kill_parent_at": N      on counted call N, SIGTERM the orchestrator, then exit
  "move_tag": true | REV   on the first call, move tests-locked to main~1 (or REV)
  "hypothesis": "..."      HYPOTHESIS line on escalation calls
  "draft": {path: text}    what a draft session (TDD_ROLE=draft) writes
  "draft_extra": {...}     draft writes outside the task's files (discarded)
  "test_fix": [ {"files": {path: text}, "delete": [path], "result": "..."} ]
                           the N-th test-fixer call (TDD_ROLE=test_fix) writes
                           these and answers with `result` (the VERDICT/... lines)

Calls are counted per role group: drafts and test fixes don't advance a
worker's solve_at.

Every call appends a JSON line to calls.log next to the scenario file.
"""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path


def main():
    scenario_path = Path(sys.argv[1])
    scenario = json.loads(scenario_path.read_text())
    log_path = scenario_path.with_name("calls.log")
    tid = os.environ["TDD_TASK_ID"]
    spec = scenario.get(tid, {})
    prompt = sys.stdin.read()

    calls = []
    if log_path.exists():
        calls = [json.loads(l) for l in log_path.read_text().splitlines() if l.strip()]
    role = os.environ.get("TDD_ROLE", "worker")
    group = "worker" if role in ("worker", "escalation") else role
    mine = [c for c in calls if c["task"] == tid and c.get("group", "worker") == group]
    rate_limited_so_far = sum(1 for c in mine if c["kind"] == "rate_limited")
    counted = sum(1 for c in mine if c["kind"] != "rate_limited") + 1

    entry = {
        "task": tid,
        "iteration": os.environ.get("TDD_ITERATION"),
        "model": os.environ.get("TDD_MODEL"),
        "session": os.environ.get("TDD_SESSION", ""),
        "escalation": os.environ.get("TDD_ESCALATION"),
        "port": os.environ.get("TDD_PORT"),
        "db": os.environ.get("DATABASE_URL", ""),
        "worker_flag": os.environ.get("TDD_PIPELINE_WORKER"),
        "cwd": os.getcwd(),
        "digest_in_prompt": "An earlier session already tried" in prompt,
        "logs_in_prompt": "The log of every attempt" in prompt,
        "role": role,
        "group": group,
        "add_dirs": [d for d in os.environ.get("TDD_ADD_DIRS", "").split(os.pathsep) if d],
        "independent_note": "against an independent implementation" in prompt,
        "draft_in_prompt": "independent draft" in prompt.lower(),
        "sees_tests": any(Path(".").glob("tests/*.py")) or any(Path(".").rglob("conftest.py")),
        "has_git": Path(".git").exists(),
        "prompt_head": prompt[:4000],
    }

    def emit(result, is_error=False, kind="ok", **service):
        entry["kind"] = kind
        with log_path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
        print(json.dumps({
            "type": "result",
            "subtype": "success" if not is_error else "error_during_execution",
            "is_error": is_error,
            "result": result,
            "session_id": f"fake-{tid}-{counted}",
            "usage": {"input_tokens": 100, "output_tokens": 10, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 50},
            "total_cost_usd": 0.01,
            **service,
        }))

    if role == "draft":
        for path, text in {**(spec.get("draft") or {}), **(spec.get("draft_extra") or {})}.items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text)
        emit("Drafted.\nDRAFT: call %d" % counted)
        return

    if role == "test_fix":
        fixes = spec.get("test_fix") or []
        fx = fixes[min(counted, len(fixes)) - 1] if fixes else {"result": "VERDICT: code\nWHY: nothing scripted"}
        for path, text in (fx.get("files") or {}).items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text)
        for path in fx.get("delete") or []:
            Path(path).unlink()
        emit("Looked at the test.\n" + fx.get("result", ""))
        return

    # A real limit is signalled in service fields; the result text stays bland
    # on purpose, so the orchestrator is tested on the field, not the words.
    if rate_limited_so_far < spec.get("rate_limited_calls", 0):
        emit("API Error", is_error=True, kind="rate_limited", api_error_status=429)
        return

    # Noise: the worker's own words (and, via `noise_file`, the test output)
    # talk about "429 rate limit" — as a project that fakes an HTTP client
    # would — without any service-level limit.
    if spec.get("noise_at") == counted:
        if spec.get("noise_file"):
            for path, text in spec["noise_file"].items():
                Path(path).write_text(text)
        emit("The mocked client returned 429 rate limit exceeded; too many requests. Retrying the design.\n"
             "TRIED: call %d, studied the 429 rate limit path" % counted,
             is_error=bool(spec.get("noise_is_error")), kind="noise")
        return

    if spec.get("move_tag") and counted == 1:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, check=True).stdout.strip()
        root = str(Path(common).parent)
        target = spec["move_tag"] if isinstance(spec["move_tag"], str) else "main~1"
        subprocess.run(["git", "-C", root, "tag", "-f", "tests-locked", target], capture_output=True, check=True)

    if spec.get("kill_parent_at") == counted:
        entry["kind"] = "killed_parent"
        with log_path.open("a") as f:
            f.write(json.dumps(entry) + "\n")
        os.kill(os.getppid(), signal.SIGTERM)
        return

    for path, text in (spec.get("extra") or {}).items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text)

    solved = False
    deps_ok = all(s in Path(p).read_text() for p, s in (spec.get("requires") or {}).items() if Path(p).exists()) and all(
        Path(p).exists() for p in (spec.get("requires") or {})
    )
    entry["deps_ok"] = deps_ok
    if not spec.get("never") and counted >= spec.get("solve_at", 1) and deps_ok:
        for path, text in (spec.get("files") or {}).items():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text)
        solved = True

    lines = [f"TRIED: call {counted}, {'wrote the implementation' if solved else 'no change'}"]
    if os.environ.get("TDD_ESCALATION") == "1" and spec.get("hypothesis"):
        lines.append(f"HYPOTHESIS: {spec['hypothesis']}")
    emit("Worked on it.\n" + "\n".join(lines))


if __name__ == "__main__":
    main()
