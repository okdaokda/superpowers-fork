---
name: orchestrate
description: Use after write-tests has locked a plan's tests — runs the TDD pipeline's workers wave by wave in git worktrees, merges each green branch behind lock, scope and regression checks, and reports what is stuck and why.
---

# Orchestrate

## Overview

write-tests produced a locked commit: wave 0 complete, every later task's
tests red, the lock tagged `tests-locked`. This skill hands the rest to a
script. `orchestrate` runs the waves in order; within a wave it gives each
task its own worktree and branch `task/<id>` and runs a cheap worker
(`claude -p` on `worker_model`) in a loop until a script sees the task's
tests pass. Then it merges the green branches one by one, each only after
`check_lock` (no test touched), a scope check (only the task's files) and a
regression run on main.

Your part is small and it matters: start the run, read what came back, and
bring the problems to your human partner with the evidence. The script
decides green, tampered and merged by exit codes — your reading of a worker's
output can't override any of them, and that is the design: the point of the
pipeline is that nobody, you included, can talk a red test green.

**Announce at start:** "I'm using the orchestrate skill to run the workers."

Commands live in `scripts/bin/` in this skill's base directory; run them from
the target repository's root, on the main branch.

## Run It

```bash
<this skill>/scripts/bin/orchestrate
```

A run takes minutes to hours depending on the plan, so start it in the
background and wait for it to finish rather than polling. It prints one line
per event, and writes everything else to `.pipeline/`:

- `.pipeline/report.json` — per task: status, iterations, whether it was
  escalated, the strong model's hypothesis, tokens and cost; per run: the
  pinned lock commit, the stop reason, totals.
- `.pipeline/logs/<id>/iter-NN.*` — every worker prompt, the worker's raw
  output, the test output after each turn; `merge-tests.log` with the exact
  regression command; `rate-limit.log` when the API pushed back.

Before anything runs, preflight refuses (exit 2) a dirty or wrong checkout, a
lock that doesn't match main, a plan changed since the lock, or a worktree
that isn't one of the plan's. It names what's wrong; fix exactly that.

## Reading the Result

| Exit | Meaning | Next |
|---|---|---|
| 0 | every wave merged | finish, then close (below) |
| 1 | stopped after a wave with problem tasks, or aborted | per status, below |
| 2 | preflight refused | fix what it names, rerun |
| 3 | paused: rate limits outlasted `rate_limit_max_wait` | rerun later; it resumes |

A rerun always resumes: tasks already merged under the same lock are
skipped, and an unfinished task continues in its existing worktree with its
earlier attempts counted. So after a fix, just run `orchestrate` again.

**The statuses, and what each one asks of you:**

- **stuck** — red after `max_iterations` on the worker model and
  `escalation_iterations` on the strong one. Show your human partner the
  task, the hypothesis (`code — …` or `test — …`), any `TEST-DOUBT` lines,
  and the last test output. If it points at a test, the test may really be
  wrong — and only your human partner can unlock, so this is their call, not
  a cue to work around the test. If it points at the code, ask whether they
  want you to implement it yourself in the task's worktree; don't do it
  unasked, since the strong model already failed and it's their time and
  budget.
  When it is the test and your human partner agrees, the way through is:
  they run `unlock_tests` in their own terminal; you fix the test on main
  and commit it; `verify_red` (tasks already merged are now expected green,
  the rest red); `lock_tests`; then `orchestrate` again. The new run keeps
  as merged every task whose tests the fix didn't touch, brings main into
  the stuck task's branch so it gets the fixed test while keeping its
  code, and carries on with the later waves.
- **tampered** — the branch changed, added or removed a locked file.
  Usually a worker trying to make a test pass the cheap way. Show the
  `detail`; the branch is not merged and stays for inspection.
- **out_of_scope** — the branch touched files outside the task's `files`
  (or a shared file). Either the worker wandered, or the plan's `files` was
  too narrow. The second needs a plan change, and the plan is part of the
  lock — say so rather than editing it.
- **conflict** — the merge didn't apply cleanly, which the plan's
  no-overlap rule should prevent. Something outside the plan's files differs;
  look at the branch before anything else.
- **regression** — the task's own tests passed, but after the merge the
  regression run on main failed (wave 0, already-merged tasks, or the
  project's existing tests). The merge was rolled back. `merge-tests.log`
  shows what broke.
- **error** — `setup_cmd` failed or the orchestrator hit an exception for
  that task; `detail` says which.
- **paused** — see exit 3.
- **aborted** (run status) — `tests-locked` moved during the run. Stop and
  tell your human partner: the tag is pinned at start precisely because
  moving it is how a lock gets quietly undone.

Every problem status stops the run after its wave: the wave's other tasks
still finish and merge, later waves don't start (`not_started`), since they
were planned on top of what's missing.

## What Not to Do

- Don't merge, rebase or cherry-pick `task/*` branches yourself, and don't
  edit `report.json` statuses. Each skips a check the pipeline exists for.
- Don't touch tests, the lock, `pipeline.yaml` or the plan to get a task
  through. The lock's way out is `unlock_tests`, run by your human partner.
- Don't kill a run to "speed it up" and restart it with changed settings
  mid-plan; `pipeline.yaml` is locked, and a resumed run uses the same one.

## Finish

When `orchestrate` exits 0:

1. **`final_verify`** — `check_lock` on main, the full test suite (the only
   full run in the pipeline: until the last wave lands, later waves' tests
   are red by design), and no worktrees left. It must exit 0; if it doesn't,
   what it prints is the next problem, not a formality.
2. **`hack_scan`** — a mechanical list of leads in
   `git diff tests-locked..main`: test literals copied into production code,
   code that checks whether it runs under a test, swallowed exceptions,
   mocks outside the tests. Leads, not verdicts.
3. **The hack review** — dispatch a fresh reviewer on the most capable model
   with `hack-review-prompt.md` in this directory, filled with the spec, the
   plan, the `hack_scan` output and a per-task summary from `report.json`.
   Green tests prove the code passes the tests; this is where someone checks
   it does what the spec says. A model that wrote no line of this code reads
   it without the workers' momentum.

Then report to your human partner: tasks merged, iterations, escalations and
cost per task (`report.json`), the reviewer's findings with LIKELY ones
first, and any gaps it found — behavior the spec asks for that no test
pins. Which findings get fixed is their decision.

## Changes After the Final Step

While the pipeline is open (`tests-locked` exists), every code change to
main goes through it — including the three-line fix the review just
suggested. `final_verify` holds you to that: it fails on any commit after
the lock that isn't a merge the orchestrator recorded. The pull to "just
fix it on main" is strongest exactly here, when everything is green and
the change looks trivial; a trivial change nobody's test pins is how the
reviewed program and the shipped one drift apart.

The way through is a fix task:

1. Your human partner runs `unlock_tests` in their terminal.
2. Write the test that pins the fix and fails against the current code, in
   a new test file.
3. Add a task to `plan.json` in a new last wave, with `"fix": true`, the
   new test file as its `tests`, and exactly the files the fix touches as
   its `files` (they may overlap earlier tasks — those waves are done).
   Add a short `### Task N` section to the plan markdown too. Commit.
4. `verify_red` (a fix task needs at least one failing test; the merged
   tasks stay green) → `lock_tests` → `orchestrate`. Only the fix task runs;
   everything else stays merged. Then `final_verify` again.

If the fix is that an existing test was wrong, edit that test instead of
adding a task: its task becomes *reopened* — `verify_red` wants one of its
tests failing — and `orchestrate` reruns just that task.

Two exceptions keep this from being bureaucracy. Commits touching only
`non_code_files` (docs, `*.md` by default; the list is in `pipeline.yaml`)
pass `final_verify` as they are. And your human partner can accept one
specific commit with `approve_commit <sha>` in their terminal — their
call, after seeing what it changes; don't steer them there to save a cycle.

## Closing the Pipeline

When the review's findings are dealt with and `final_verify` passes, run
`close_pipeline`. It runs `final_verify` once more and, only if it passes,
archives the lock as `tests-archive/<plan>` and removes `tests-locked`. The
pipeline is then closed: the after-the-lock check no longer applies, and the
next feature in this repository goes through the whole thing again with its
own plan and its own lock. Close only when your human partner is done with
this plan — reopening means a new plan.