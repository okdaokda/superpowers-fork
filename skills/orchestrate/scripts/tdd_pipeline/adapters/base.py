"""What every runner adapter reports.

verify_red needs more than an exit code: it has to know, per test, whether it
passed, and if it failed, with which exception. Each adapter turns its
runner's machine-readable output into this shape.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from ..runner import CmdResult

PASSED, FAILED, ERROR, SKIPPED = "passed", "failed", "error", "skipped"


@dataclass
class Case:
    file: str  # repo-relative test file
    name: str  # test id within the file
    outcome: str  # PASSED / FAILED / ERROR / SKIPPED
    exc_type: str = ""  # exception class name for FAILED/ERROR, "" if unknown
    message: str = ""
    phase: str = "call"  # "setup", "call" or "teardown"


@dataclass
class Report:
    cases: list[Case] = field(default_factory=list)
    # Files that failed to import/collect, with the reason.
    collection_errors: dict[str, str] = field(default_factory=dict)
    result: CmdResult | None = None
    # Set when the runner's report could not be produced or read at all.
    fatal: str = ""

    def by_file(self) -> dict[str, list[Case]]:
        out: dict[str, list[Case]] = {}
        for c in self.cases:
            out.setdefault(c.file, []).append(c)
        return out


class Adapter(ABC):
    @abstractmethod
    def run_detailed(
        self, test_cmd: str, tests: list[str], root: Path, cwd: Path, timeout: int, env: dict | None = None
    ) -> Report:
        """Run `tests` (paths relative to cwd) with per-test outcomes.

        root is the main checkout ({root} in test_cmd, where the virtualenv
        lives); cwd is where they run — the same, a worktree, or a draft copy.
        """
