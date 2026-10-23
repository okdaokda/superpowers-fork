"""PLAN.json: the machine-readable twin of a writing-plans plan.

    {
      "version": 1,
      "spec": "docs/superpowers/specs/2026-10-18-calc-design.md",
      "plan": "docs/superpowers/plans/2026-10-18-calc.md",
      "tasks": [
        {"id": "1", "desc": "...", "tests": ["tests/test_errors.py"],
         "files": ["calc/errors.py", "calc/__init__.py"], "wave": 0},
        ...
      ]
    }

Wave 0 holds the shared interfaces and is written in full by write-tests; waves
1+ go to workers, which run in parallel within a wave, so their `files` must
not overlap and may not include shared files.

A task may carry "fix": true — a change to already-merged code, added after
the pipeline's final step. Its tests fail against the current code rather
than against a stub. A fix task for a failed smoke scenario also names it:
"smoke": "tests/smoke/test_start.py::test_greeting" (lock_fix_tasks --smoke).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import paths

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass
class Task:
    id: str
    desc: str
    tests: list[str]
    files: list[str]
    wave: int
    fix: bool = False
    smoke: str = ""


@dataclass
class Plan:
    spec: str
    plan: str
    tasks: list[Task]
    source: str = ""
    raw: dict = field(default_factory=dict)

    def waves(self) -> list[int]:
        return sorted({t.wave for t in self.tasks})

    def tasks_in(self, wave: int) -> list[Task]:
        return [t for t in self.tasks if t.wave == wave]

    def task(self, task_id: str) -> Task:
        for t in self.tasks:
            if t.id == task_id:
                return t
        raise KeyError(task_id)

    def all_tests(self) -> list[str]:
        return [p for t in self.tasks for p in t.tests]


class PlanError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


def load(path: Path, root: Path | None = None, shared_files=None) -> Plan:
    """Parse and validate. Raises PlanError listing every problem found."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PlanError([f"{path}: no such file"])
    except json.JSONDecodeError as e:
        raise PlanError([f"{path}: invalid JSON: {e}"])
    return from_dict(data, source=str(path), root=root, shared_files=shared_files)


def from_dict(data, source: str = "PLAN.json", root: Path | None = None, shared_files=None) -> Plan:
    errors: list[str] = []
    if not isinstance(data, dict):
        raise PlanError([f"{source}: top level must be an object"])

    unknown = sorted(set(data) - {"version", "spec", "plan", "tasks"})
    if unknown:
        errors.append(f"unknown top-level keys: {', '.join(unknown)}")
    if data.get("version", 1) != 1:
        errors.append("version must be 1")

    doc_paths = {}
    for key in ("spec", "plan"):
        val = data.get(key)
        if not isinstance(val, str) or not val:
            errors.append(f"{key}: required, the repo-relative path of the {key} document")
            continue
        try:
            doc_paths[key] = paths.normalize(val)
        except paths.PathError as e:
            errors.append(f"{key}: {e}")
            continue
        if root is not None and not (root / doc_paths[key]).is_file():
            errors.append(f"{key}: {doc_paths[key]} does not exist")

    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        errors.append("tasks: required, a non-empty list")
        raw_tasks = []

    tasks: list[Task] = []
    seen_ids: set[str] = set()
    for i, rt in enumerate(raw_tasks):
        where = f"tasks[{i}]"
        if not isinstance(rt, dict):
            errors.append(f"{where}: must be an object")
            continue
        tid = rt.get("id")
        if isinstance(tid, int) and not isinstance(tid, bool):
            tid = str(tid)
        if not isinstance(tid, str) or not ID_RE.match(tid):
            errors.append(f"{where}: id must be letters, digits, '.', '_' or '-' (it becomes branch task/<id>)")
            tid = f"#{i}"
        else:
            where = f"task {tid}"
            if tid in seen_ids:
                errors.append(f"{where}: duplicate id")
            seen_ids.add(tid)
        unknown = sorted(set(rt) - {"id", "desc", "tests", "files", "wave", "fix", "smoke"})
        if unknown:
            errors.append(f"{where}: unknown keys: {', '.join(unknown)}")
        desc = rt.get("desc")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"{where}: desc required")
            desc = ""
        wave = rt.get("wave")
        if not isinstance(wave, int) or isinstance(wave, bool) or wave < 0:
            errors.append(f"{where}: wave must be an integer >= 0")
            wave = -1
        lists = {}
        for key in ("tests", "files"):
            val = rt.get(key)
            if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
                errors.append(f"{where}: {key} must be a list of paths")
                lists[key] = []
                continue
            normed = []
            for p in val:
                try:
                    normed.append(paths.normalize(p))
                except paths.PathError as e:
                    errors.append(f"{where}: {key}: {e}")
            if len(set(normed)) != len(normed):
                errors.append(f"{where}: {key} lists a path twice")
            lists[key] = normed
        for t in lists["tests"]:
            if paths.is_dir_entry(t):
                errors.append(f"{where}: tests must name files, not directories ({t})")
        if wave >= 1 and not lists["tests"]:
            errors.append(f"{where}: a worker task needs at least one test file; its tests are how the pipeline knows it is done")
        if not lists["files"]:
            errors.append(f"{where}: files must list what the task may change")
        fix = rt.get("fix", False)
        if not isinstance(fix, bool):
            errors.append(f"{where}: fix must be true or false")
            fix = False
        if fix and wave == 0:
            errors.append(f"{where}: a fix task changes merged code, so it can't be in wave 0")
        smoke = rt.get("smoke", "")
        if not isinstance(smoke, str):
            errors.append(f"{where}: smoke must be the id of the failed smoke scenario")
            smoke = ""
        if smoke and not fix:
            errors.append(f"{where}: smoke names the scenario a fix task repairs, so it needs \"fix\": true")
        tasks.append(Task(id=tid, desc=desc, tests=lists["tests"], files=lists["files"], wave=wave, fix=fix, smoke=smoke))

    errors.extend(_cross_checks(tasks, shared_files))
    if errors:
        raise PlanError([f"{source}: {e}" for e in errors])
    return Plan(spec=doc_paths["spec"], plan=doc_paths["plan"], tasks=tasks, source=source, raw=data)


def _cross_checks(tasks: list[Task], shared_files) -> list[str]:
    errors = []

    # A test file belongs to exactly one task: per-task runs, the regression set
    # and stuck reports all depend on knowing whose test failed.
    owner: dict[str, str] = {}
    for t in tasks:
        for p in t.tests:
            if p in owner and owner[p] != t.id:
                errors.append(f"{p} is a test of both task {owner[p]} and task {t.id}")
            owner.setdefault(p, t.id)

    # Tests are locked; no task may own them as editable files.
    for t in tasks:
        for f in t.files:
            for p, tid in owner.items():
                if paths.covers(f, p):
                    errors.append(f"task {t.id}: files entry {f} covers test {p} (task {tid}); tests are locked and cannot be a task's files")

    # Same-wave tasks run in parallel worktrees and merge one after another;
    # overlapping files would make the later merge a conflict by construction.
    by_wave: dict[int, list[Task]] = {}
    for t in tasks:
        by_wave.setdefault(t.wave, []).append(t)
    for wave, group in sorted(by_wave.items()):
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                for fa in a.files:
                    for fb in b.files:
                        if paths.overlaps(fa, fb):
                            errors.append(f"wave {wave}: tasks {a.id} and {b.id} both touch {fa if len(fa) <= len(fb) else fb}")

    if shared_files:
        for t in tasks:
            if t.wave >= 1:
                for f in t.files:
                    pat = paths.matches_any(shared_files, f)
                    if pat:
                        errors.append(f"task {t.id} (wave {t.wave}): {f} is a shared file ({pat}); shared files belong to wave 0")
    return errors
