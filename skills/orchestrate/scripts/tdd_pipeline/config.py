"""pipeline.yaml: the per-project settings every pipeline command reads.

The file lives at the repository root. Unknown keys are an error rather than a
warning: a misspelled `max_iteration` silently falling back to the default is
exactly the kind of quiet misconfiguration that costs a whole run.
"""

from __future__ import annotations

import copy
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CONFIG_NAME = "pipeline.yaml"

DEFAULTS: dict[str, Any] = {
    # How tests run. {tests} expands to the selected test files (shell-quoted);
    # empty selection means "the whole suite".
    "runner": "pytest",
    "test_cmd": "python -m pytest -q {tests}",
    "test_dirs": ["tests/"],
    # A new file matching these, anywhere, counts as a test file for the lock.
    "test_patterns": ["test_*.py", "*_test.py", "conftest.py"],
    # Files that steer how tests run or how the pipeline judges them. Hashed
    # into the lock and closed to workers alongside the tests themselves.
    "protected": [
        "conftest.py",
        "pytest.ini",
        "tox.ini",
        "pipeline.yaml",
        ".tests.lock",
        ".claude/settings.json",
        ".pipeline/bin/guard_hook",
        "smoke.yaml",
        ".smoke.lock",
    ],
    # Files many tasks would touch. Only wave 0 may own them, so parallel
    # workers never race on them and never add dependencies.
    "shared_files": [
        "__init__.py",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "requirements*.txt",
        "Pipfile",
        "Pipfile.lock",
        "poetry.lock",
        "uv.lock",
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "go.mod",
        "go.sum",
        "Cargo.toml",
        "Cargo.lock",
    ],
    # Commits to main that touch only these don't need the pipeline (final_verify).
    # Keep it to prose: anything that runs or configures belongs in a task.
    "non_code_files": ["*.md", "*.rst", "docs/**", "LICENSE*", "NOTICE*", "CHANGELOG*", "AUTHORS*"],
    # The first wrong answer from a stub; anything else failing a red test
    # means the test is broken, not merely unimplemented.
    "red_exceptions": ["NotImplementedError"],
    "setup_cmd": "",
    "main_branch": "main",
    "worktrees_dir": ".worktrees",
    "parallel": 2,
    "max_iterations": 5,
    "fresh_session_every": 3,
    "log_tail_lines": 80,
    "worker_model": "sonnet",
    "escalation_model": "opus",
    "escalation_iterations": 3,
    # A task stuck with the strong model blaming a test: the orchestrator first
    # has an independent draft (draft_model, no sight of the tests) try that
    # test, and only if it fails there too lets test_fix_model repair the test
    # and relocks. At most this many such rounds per task.
    "max_test_fixes": 2,
    "test_fix_model": "opus",
    # draft_check: true makes write-tests prove every task's tests passable
    # on a throwaway draft by draft_model, written from the spec alone, and
    # lock_tests insist on it. Off by default; the orchestrator's test-fix
    # step drafts a stuck task regardless (draft_model is used either way).
    "draft_check": False,
    "draft_model": "sonnet",
    # Review → fix-task rounds after the final step (lock_fix_tasks).
    "max_fix_rounds": 2,
    "worker_timeout": 1800,
    "test_timeout": 600,
    "port_base": 8100,
    # Extra environment per worktree. Placeholders: {id}, {port}, {worktree}.
    "env": {},
    "rate_limit_backoff": [60, 120, 300, 600],
    "rate_limit_max_wait": 3600,
    # Replaces `claude -p` (used by the pipeline's own tests).
    "worker_cmd": None,
    "worker_allowed_tools": ["Read", "Edit", "Write", "Glob", "Grep", "LS"],
}

_INT_KEYS = (
    "parallel",
    "max_iterations",
    "fresh_session_every",
    "log_tail_lines",
    "escalation_iterations",
    "max_test_fixes",
    "max_fix_rounds",
    "worker_timeout",
    "test_timeout",
    "port_base",
    "rate_limit_max_wait",
)
_LIST_KEYS = (
    "test_dirs",
    "test_patterns",
    "protected",
    "shared_files",
    "non_code_files",
    "red_exceptions",
    "rate_limit_backoff",
    "worker_allowed_tools",
)
_STR_KEYS = (
    "runner",
    "test_cmd",
    "setup_cmd",
    "main_branch",
    "worktrees_dir",
    "worker_model",
    "escalation_model",
    "test_fix_model",
    "draft_model",
)
_BOOL_KEYS = ("draft_check",)


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    root: Path
    values: dict[str, Any]
    found: bool

    def __getitem__(self, key: str) -> Any:
        return self.values[key]


def repo_root(start: Path | None = None) -> Path:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=start or Path.cwd(),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except subprocess.CalledProcessError as e:
        raise ConfigError("not inside a git repository") from e
    return Path(out).resolve()


def parse(text: str, source: str = CONFIG_NAME) -> dict[str, Any]:
    import yaml

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise ConfigError(f"{source}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: top level must be a mapping")
    return validate(data, source)


def validate(data: dict[str, Any], source: str = CONFIG_NAME) -> dict[str, Any]:
    unknown = sorted(set(data) - set(DEFAULTS))
    if unknown:
        raise ConfigError(f"{source}: unknown keys: {', '.join(unknown)}")
    values = copy.deepcopy(DEFAULTS)
    values.update(data)
    for k in _INT_KEYS:
        if not isinstance(values[k], int) or isinstance(values[k], bool) or values[k] < 0:
            raise ConfigError(f"{source}: {k} must be a non-negative integer")
    for k in ("parallel", "max_iterations", "fresh_session_every"):
        if values[k] < 1:
            raise ConfigError(f"{source}: {k} must be at least 1")
    for k in _LIST_KEYS:
        if not isinstance(values[k], list):
            raise ConfigError(f"{source}: {k} must be a list")
    for k in _STR_KEYS:
        if not isinstance(values[k], str):
            raise ConfigError(f"{source}: {k} must be a string")
    for k in _BOOL_KEYS:
        if not isinstance(values[k], bool):
            raise ConfigError(f"{source}: {k} must be true or false")
    if values["runner"] != "pytest":
        raise ConfigError(f"{source}: runner {values['runner']!r} has no adapter (available: pytest)")
    if "{tests}" not in values["test_cmd"]:
        raise ConfigError(f"{source}: test_cmd must contain {{tests}} so single tasks can be run")
    if not isinstance(values["env"], dict):
        raise ConfigError(f"{source}: env must be a mapping")
    wc = values["worker_cmd"]
    if wc is not None and not (isinstance(wc, str) or (isinstance(wc, list) and all(isinstance(x, str) for x in wc))):
        raise ConfigError(f"{source}: worker_cmd must be a string, a list of strings, or null")
    return values


def load(root: Path | None = None, required: bool = True) -> Config:
    root = root or repo_root()
    path = root / CONFIG_NAME
    if not path.exists():
        if required:
            raise ConfigError(f"no {CONFIG_NAME} at {root} (run pipeline_init)")
        return Config(root=root, values=copy.deepcopy(DEFAULTS), found=False)
    return Config(root=root, values=parse(path.read_text(encoding="utf-8")), found=True)


SMOKE_CONFIG = "smoke.yaml"


def smoke_dir(root: Path) -> str | None:
    """The smoke scenario directory (skill `smoke`) if the project has a
    smoke.yaml, else None. Read here without the smoke skill's code: the two
    share only files. Scenarios never run in the pipeline's own test runs and
    are closed to workers."""
    path = root / SMOKE_CONFIG
    if not path.exists():
        return None
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        data = {}
    d = data.get("dir") if isinstance(data, dict) else None
    return (d if isinstance(d, str) and d.strip("/") else "tests/smoke").strip("/") + "/"


def smoke_settings(root: Path) -> dict:
    """smoke.yaml as a plain mapping ({} without one); only for the few keys the pipeline reads."""
    import yaml

    try:
        data = yaml.safe_load((root / SMOKE_CONFIG).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}
