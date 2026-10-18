"""final_verify and close_pipeline: the end of a pipeline run.

final_verify — runs every check, reports all, exit 1 if any fails:
  1. check_lock on the main branch — the merged result still has the locked tests;
  2. every commit on main after the lock came through the pipeline: a merge the
     orchestrator recorded, or a commit touching only non_code_files, or one a
     person approved with approve_commit. Anything else is a change nobody's
     tests or review saw;
  3. the main checkout is clean and on the main branch;
  4. the whole suite passes — the only full run in the pipeline, since until
     the last wave is merged the later waves' tests are red by design;
  5. no worktree is left besides the main checkout.
It applies only while a pipeline is open (tag tests-locked exists): exit 3
otherwise.

close_pipeline — final_verify, and only if it passes, moves the lock to
tests-archive/<plan> and removes tests-locked. The pipeline is then closed:
check 2 no longer applies, and the next feature in the repo locks afresh.
It is a separate step on purpose: fixes after the hack review go through a
new task, which needs the pipeline still open.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import gitutil, lock, paths, runner
from .config import Config
from .gitutil import APPROVED_PREFIX, ARCHIVE_PREFIX, LOCK_TAG


def _recorded_merges(root: Path) -> set[str]:
    try:
        data = json.loads((root / ".pipeline" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {t.get("merge_commit") for t in (data.get("tasks") or {}).values() if t.get("merge_commit")}


def outside_commits(root: Path, cfg: Config) -> tuple[list[str], list[str]]:
    """(problems, notes) for first-parent commits on main after the lock."""
    main = cfg["main_branch"]
    shas = [s for s in gitutil.out(root, "rev-list", "--first-parent", "--reverse", f"{LOCK_TAG}..{main}").splitlines() if s]
    merges = _recorded_merges(root)
    problems, notes = [], []
    for sha in shas:
        subject = gitutil.out(root, "log", "-1", "--format=%s", sha)
        short = sha[:10]
        if sha in merges:
            continue
        files = [f for f in gitutil.out(root, "diff", "--name-only", f"{sha}^1", sha).splitlines() if f]
        if files and all(paths.matches_any(cfg["non_code_files"], f) for f in files):
            notes.append(f"  {short} {subject} — non-code only ({', '.join(files[:5])})")
            continue
        if gitutil.ref_exists(root, f"refs/tags/{APPROVED_PREFIX}{short}"):
            notes.append(f"  {short} {subject} — approved by a person (approve_commit)")
            continue
        code = [f for f in files if not paths.matches_any(cfg["non_code_files"], f)]
        problems.append(f"  {short} {subject} — changes {', '.join(code[:5]) or 'nothing listed'}")
    return problems, notes


def final_verify(root: Path, cfg: Config) -> tuple[int, list[str]]:
    lines: list[str] = []
    if not gitutil.tag_exists(root):
        archived = gitutil.out(root, "tag", "--list", f"{ARCHIVE_PREFIX}*").splitlines()
        last = f" (closed: {', '.join(archived[-3:])})" if archived else ""
        return 3, [f"final_verify: no open pipeline — no {LOCK_TAG} tag{last}"]
    failed = False
    main = cfg["main_branch"]

    rc, out = lock.check_lock(root, main)
    lines.extend(out)
    failed |= rc != 0

    problems, notes = outside_commits(root, cfg)
    if problems:
        failed = True
        lines.append(
            f"final_verify: {len(problems)} commit(s) on {main} after the lock changed code outside the pipeline — "
            "no locked test or review saw them. Send the change through a fix task (unlock, test, new task, lock, "
            "orchestrate), or have a person approve it with approve_commit <sha>:"
        )
        lines.extend(problems)
    if notes:
        lines.append(f"final_verify: commits on {main} after the lock accepted without the pipeline:")
        lines.extend(notes)

    dirty = gitutil.status_paths(root)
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


def close_pipeline(root: Path, cfg: Config) -> tuple[int, list[str]]:
    rc, lines = final_verify(root, cfg)
    if rc != 0:
        return rc, lines + ["close_pipeline: not closed — final_verify must pass first"]
    manifest = lock.locked_manifest(root) or {}
    base = Path(manifest.get("plan") or "plan").name
    for suffix in (".plan.json", ".json"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    name, n = f"{ARCHIVE_PREFIX}{base}", 1
    while gitutil.ref_exists(root, f"refs/tags/{name}"):
        n += 1
        name = f"{ARCHIVE_PREFIX}{base}-{n}"
    sha = gitutil.out(root, "rev-parse", f"{LOCK_TAG}^{{commit}}")
    gitutil.git(root, "tag", name, sha)
    gitutil.git(root, "tag", "-d", LOCK_TAG)

    report = root / ".pipeline" / "report.json"
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
        data.update(status="closed", archived_as=name)
        report.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass
    return 0, lines + [
        f"close_pipeline: closed — lock {sha[:10]} archived as {name}, {LOCK_TAG} removed. "
        "The next feature in this repository locks afresh."
    ]
