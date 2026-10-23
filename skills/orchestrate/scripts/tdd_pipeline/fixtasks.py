"""lock_fix_tasks: add fix tasks after the final step, without unlock_tests.

After the hack review, each finding to fix becomes a fix task: a new failing
test plus a plan.json entry in a new last wave with "fix": true. Until now
that meant unlock_tests — a person at a terminal — because lock_tests can't
run while the lock exists. This command relocks instead, and it can do so
without a person because it can only *add*:

  - the pipeline is open and finished: every wave 1+ task of the locked plan
    is merged, and main has no commit outside the pipeline;
  - the locked plan's tasks are unchanged, entry for entry (no task's `files`
    widened); the new tasks all have "fix": true and share one new last wave;
  - no locked file changed; new files only under test_dirs, and no new
    conftest.py, which could override the fixtures of locked tests;
  - the uncommitted changes are exactly those: new tests, plan.json, the
    plan's markdown, test lessons;
  - draft_check passed for the new tasks, and verify_red holds (each fix task
    fails on the current code, everything merged stays green);
  - fewer than max_fix_rounds such rounds so far.

Nothing an earlier test demanded can be weakened through it. It commits the
additions and relocks (lock.relock), counting the round in the manifest.

With --smoke the round answers a failed smoke run (skill `smoke`) instead of
the review: every new task names its scenario in "smoke", its test reproduces
the failure on fakes, and the round counts toward max_smoke_rounds from
smoke.yaml — a separate budget, so smoke failures don't use up review rounds.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import draft, final, gitutil, lessons, lock
from .config import SMOKE_CONFIG, Config, smoke_settings
from .gitutil import LOCK_TAG
from .plan import Plan
from .verify import prior_state, verify_red


def lock_fix_tasks(root: Path, cfg: Config, plan: Plan, plan_path: str, smoke: bool = False) -> tuple[int, list[str]]:
    head = "lock_fix_tasks --smoke:" if smoke else "lock_fix_tasks:"
    if not gitutil.tag_exists(root):
        return 3, [f"{head} no open pipeline ({LOCK_TAG} missing) — fix tasks go through write-tests and lock_tests"]
    if gitutil.current_branch(root) != cfg["main_branch"]:
        return 1, [f"{head} run it on {cfg['main_branch']!r}"]
    manifest = lock.locked_manifest(root) or {}
    if manifest.get("plan") != plan_path:
        return 1, [f"{head} the lock is for {manifest.get('plan')!r}, not {plan_path!r}"]
    problems: list[str] = []

    if smoke:
        if not (root / SMOKE_CONFIG).exists():
            return 1, [f"{head} no {SMOKE_CONFIG} — smoke fix rounds need the smoke stage set up"]
        mx = smoke_settings(root).get("max_smoke_rounds", 2)
        mx = mx if isinstance(mx, int) and not isinstance(mx, bool) else 2
        rounds, limit_key = int(manifest.get("smoke_rounds") or 0), "max_smoke_rounds"
    else:
        mx, rounds, limit_key = cfg["max_fix_rounds"], int(manifest.get("fix_rounds") or 0), "max_fix_rounds"
    if rounds >= mx:
        what = "failed smoke scenarios" if smoke else "findings"
        kind = "smoke fix" if smoke else "fix"
        return 1, [f"{head} {rounds} {kind} round(s) already ({limit_key}: {mx}) — the remaining {what} go to your human "
                   "partner; unlock_tests is the manual way past this"]

    # The plan: old tasks as locked, new ones fix tasks in one new last wave.
    raw = gitutil.show(root, f"{LOCK_TAG}:{plan_path}")
    old = json.loads(raw) if raw else {}
    old_tasks = {str(t.get("id")): t for t in old.get("tasks") or []}
    cur_tasks = {str(t.get("id")): t for t in plan.raw.get("tasks") or []}
    for k in ("spec", "plan"):
        if old.get(k) != plan.raw.get(k):
            problems.append(f"plan.json: {k} changed since the lock")
    for tid, t in old_tasks.items():
        if tid not in cur_tasks:
            problems.append(f"task {tid}: removed from the plan")
        elif json.dumps(cur_tasks[tid], sort_keys=True) != json.dumps(t, sort_keys=True):
            problems.append(f"task {tid}: changed since the lock — locked tasks stay as they are; a fix is a new task")
    new = [t for t in plan.tasks if t.id not in old_tasks]
    if not new:
        problems.append("no new tasks in the plan — add each fix as a task with \"fix\": true in a new last wave")
    last = max((int(t.get("wave", 0)) for t in old_tasks.values()), default=0)
    for t in new:
        if smoke and not t.smoke:
            problems.append(f"task {t.id}: a smoke fix task names its failed scenario in \"smoke\"")
        if not smoke and t.smoke:
            problems.append(f"task {t.id}: names a smoke scenario — smoke fix tasks go through lock_fix_tasks --smoke")
        if not t.fix:
            problems.append(f"task {t.id}: a task added after the final step needs \"fix\": true")
        if t.wave != last + 1:
            problems.append(f"task {t.id}: wave {t.wave}; fix tasks of this round go in one new last wave, {last + 1}")

    # Finished, and nothing outside the pipeline on main.
    try:
        report = json.loads((root / ".pipeline" / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        report = {}
    tasks = report.get("tasks") or {}
    unmerged = [tid for tid, t in old_tasks.items() if int(t.get("wave", 0)) >= 1
                and (tasks.get(tid) or {}).get("status") != "merged"]
    if report.get("plan") != plan_path or unmerged:
        problems.append("the pipeline has not finished: not merged — " + (", ".join(unmerged) or "no report for this plan"))
    outside, _ = final.outside_commits(root, cfg)
    if outside:
        problems.append("main has commits outside the pipeline (see final_verify):" + "".join("\n    " + p.strip() for p in outside))
    rc, out = lock.check_lock(root, "HEAD")
    if rc != 0:
        problems.extend(l.strip() for l in out)

    # What changed: only additions.
    new_tests = {p for t in new for p in t.tests}
    allowed = {plan_path, plan.plan, lessons.LESSONS_REL}
    locked = manifest.get("files") or {}
    for p in gitutil.status_paths(root):
        base = p.rsplit("/", 1)[-1]
        if p in locked or p == gitutil.LOCK_FILE:
            problems.append(f"{p}: a locked file changed — fix tasks only add tests")
        elif p in allowed or p in new_tests:
            continue
        elif base == "conftest.py":
            problems.append(f"{p}: a new conftest.py could change how the locked tests run — put fixtures in the new test files")
        elif any(p.startswith(d.rstrip("/") + "/") for d in cfg["test_dirs"]) and (root / p).exists():
            continue
        else:
            problems.append(f"{p}: not a new test, the plan or its markdown — commit or remove it first")
    if problems:
        return 1, [f"{head} refused:"] + [f"  - {p}" for p in problems]

    state = prior_state(root, plan, plan_path)
    vr = verify_red(root, cfg, plan, *state)
    if not vr.ok:
        return 1, [f"{head} refused — verify_red fails:"] + [f"  - {v}" for v in vr.violations]
    no_draft = draft.gate(root, cfg, plan, plan_path, *state)
    if no_draft:
        return 1, [f"{head} refused — the new tests are not shown passable (draft_check):"] + [f"  - {v}" for v in no_draft]

    changed = gitutil.status_paths(root)
    gitutil.git(root, "add", "-A", "--", *changed)
    ids = [t.id for t in new]
    source = "smoke run" if smoke else "review"
    gitutil.git(root, "commit", "-q", "-m",
                f"Test: Fix tasks {', '.join(ids)} after {source} round {rounds + 1} (lock_fix_tasks)")
    old_sha, new_sha = lock.relock(root, cfg, plan, plan_path, vr.tests_per_task, {
        "kind": "smoke_fix_tasks" if smoke else "fix_tasks", "tasks": ids, "round": rounds + 1,
        "commit": gitutil.out(root, "rev-parse", "HEAD"), "summary": f"fix tasks {', '.join(ids)}",
    })
    nxt = "orchestrate (only the fix tasks run), final_verify, then smoke_run again." if smoke else \
        "orchestrate (only the fix tasks run), then final_verify."
    return 0, [
        f"{head} added fix task(s) {', '.join(ids)} (round {rounds + 1} of {mx}); "
        f"relocked {old_sha[:10]} → {new_sha[:10]}, the old lock kept as {gitutil.SUPERSEDED_PREFIX}{old_sha[:10]}.",
        f"Next: {nxt}",
    ]
