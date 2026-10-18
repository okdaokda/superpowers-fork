"""final_verify: the end-of-pipeline gate on the main branch.

Three independent checks, all run and all reported, exit 1 if any fails:
  1. check_lock on the main branch — the merged result still has the locked tests;
  2. the whole suite (test_cmd with no selection) passes in the main checkout —
     the only full run in the pipeline, since until the last wave is merged
     the later waves' tests are red by design;
  3. no worktree is left besides the main checkout — a leftover one is a task
     that never merged.
"""

from __future__ import annotations

from pathlib import Path

from . import gitutil, lock, runner
from .config import Config


def final_verify(root: Path, cfg: Config) -> tuple[int, list[str]]:
    lines: list[str] = []
    failed = False
    main = cfg["main_branch"]

    rc, out = lock.check_lock(root, main)
    lines.extend(out)
    failed |= rc != 0

    dirty = [p for p in gitutil.status_paths(root)]
    if dirty:
        failed = True
        lines.append(f"final_verify: the main checkout has uncommitted changes ({len(dirty)}), so the run below would not test {main}:")
        lines.extend(f"  {p}" for p in dirty[:20])
    branch = gitutil.current_branch(root)
    if branch != main:
        failed = True
        lines.append(f"final_verify: checked out {branch!r}, not {main!r}; the full run below would test the wrong branch")

    cmd = runner.expand(cfg["test_cmd"], tests=[], root=root, worktree=root)
    res = runner.run_shell(cmd, cwd=root, timeout=cfg["test_timeout"])
    if res.rc == 0:
        lines.append(f"final_verify: full suite passed ({cmd})")
    else:
        failed = True
        lines.append(f"final_verify: full suite FAILED (exit {res.rc}): {cmd}")
        lines.append(runner.tail(res.output, cfg["log_tail_lines"]))

    extra = [w for w in gitutil.worktrees(root) if Path(w["worktree"]).resolve() != root.resolve()]
    if extra:
        failed = True
        lines.append(f"final_verify: {len(extra)} worktree(s) left besides the main checkout:")
        lines.extend(f"  {w['worktree']} ({w.get('branch', 'detached')})" for w in extra)
    else:
        lines.append("final_verify: no worktrees left")

    lines.append("final_verify: " + ("FAILED" if failed else "ok"))
    return (1 if failed else 0), lines
