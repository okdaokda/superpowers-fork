"""The test fixer: what it is told, what it answers, and what the script accepts.

The orchestrator calls it only after an independent draft failed the test
the strong model blamed (see orchestrator._fix_tests). The model decides;
the script then checks the decision without trusting it:

  - VERDICT: test, and the change is not empty;
  - only test paths changed — the task's tests, files under test_dirs or
    matching test_patterns — and none of the files that steer how tests run
    (pytest.ini, tox.ini, setup.cfg, pyproject.toml, the lock, the plan…);
  - a known KIND; an expectation change cites the spec; a SELF-CHECK is given;
  - verify_red in the fixer's worktree (done by the orchestrator): the
    repaired tests still fail on the stub, everyone else's tests are as they
    were, and the task has no fewer tests than the lock recorded.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import gitutil, lessons, paths
from .config import Config
from .draft import is_test_path
from .gitutil import LOCK_FILE
from .plan import Plan, Task

PROMPT_FILE = Path(__file__).resolve().parent.parent.parent / "test-fix-prompt.md"
# Files that decide how tests run or are judged: never a test fix, even under test_dirs.
STEERING = ["pytest.ini", "tox.ini", "setup.cfg", "pyproject.toml", ".tests.lock", "pipeline.yaml", "guard_hook"]
KINDS = ("mechanics", "expectation")


@dataclass
class Answer:
    verdict: str
    kind: str
    what: str
    why: str
    spec: str
    self_check: str
    lesson: str

    @property
    def blames_test(self) -> bool:
        return self.verdict.lower().startswith("test")


def parse(turn) -> Answer:
    def first_word(v: str) -> str:
        return (v.split() or [""])[0].strip(" |.,;:").lower()

    return Answer(
        verdict=first_word(turn.line("VERDICT")),
        kind=first_word(turn.line("KIND")),
        what=turn.line("WHAT"),
        why=turn.line("WHY"),
        spec=turn.line("SPEC"),
        self_check=turn.line("SELF-CHECK"),
        lesson=turn.line("LESSON"),
    )


def prompt(task: Task, plan: Plan, *, worker_tree: Path, logs_copy: Path, hypothesis: str, worker_tail: str,
           draft_tail: str, earlier: list[dict]) -> str:
    text = PROMPT_FILE.read_text(encoding="utf-8").split("\n---\n", 1)[1]
    if earlier:
        prev = "Earlier repairs of this task's tests in this run (they did not get it through):\n" + "".join(
            f"- {e.get('what', '')} — {e.get('why', '')}\n" for e in earlier
        )
    else:
        prev = ""
    values = {
        "TASK_ID": task.id,
        "TASK_DESC": task.desc,
        "SPEC_PATH": plan.spec,
        "PLAN_PATH": plan.plan,
        "TEST_FILES": ", ".join(task.tests),
        "WORKER_TREE": str(worker_tree),
        "TASK_FILES": ", ".join(task.files),
        "LOGS_COPY": str(logs_copy),
        "LESSONS_PATH": lessons.LESSONS_REL,
        "HYPOTHESIS": hypothesis or "—",
        "EARLIER_FIXES": prev,
        "WORKER_TAIL": worker_tail,
        "DRAFT_TAIL": draft_tail,
    }
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


def changed(wt: Path) -> list[str]:
    gitutil.git(wt, "add", "-A")
    raw = gitutil.out(wt, "diff", "--cached", "--name-only", "--no-renames")
    return [p for p in raw.splitlines() if p]


def problems(ans: Answer, files: list[str], cfg: Config, plan: Plan, plan_path: str) -> list[str]:
    """Why the script refuses this fix, apart from verify_red ([] = fine so far)."""
    out = []
    if not ans.blames_test:
        return [f"the fixer did not blame the test (VERDICT: {ans.verdict or 'missing'})"]
    if not files:
        out.append("VERDICT: test, but nothing was changed")
    for p in files:
        base = p.rsplit("/", 1)[-1]
        if p in (LOCK_FILE, plan_path, plan.plan, plan.spec, lessons.LESSONS_REL) or paths.matches_any(STEERING, base):
            out.append(f"{p}: steers how tests run or are judged — not something a test fix may change")
        elif not is_test_path(p, cfg, plan):
            out.append(f"{p}: not a test file — a test fix changes tests only")
    if ans.kind not in KINDS:
        out.append(f"KIND must be mechanics or expectation, got {ans.kind or 'nothing'}")
    if ans.kind == "expectation" and not ans.spec.strip():
        out.append("KIND: expectation without a SPEC line — an expected value changes only where the spec says so")
    if not ans.self_check.strip():
        out.append("no SELF-CHECK: say which broken implementation the repaired test still catches")
    return out
