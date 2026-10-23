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
  `escalation_iterations` on the strong one, and — if the strong model
  blamed a test — after the automatic test-fix step below did what it could
  (`detail` says what: the fixer kept the test, the script rejected its fix,
  or `max_test_fixes` rounds were used up). Show your human partner the
  task, the hypothesis, `detail`, any `TEST-DOUBT` lines, the last test
  output, and the `draft_checks` and `test_fixes` the report holds. If it
  still points at a test, only your human partner can take it further, with
  `unlock_tests`; it is their call, not a cue to work around the test. If it
  points at the code, ask whether they want you to implement it yourself in
  the task's worktree; don't do it unasked, since the strong model already
  failed and it's their time and budget.
  The manual way through a wrong test: they run `unlock_tests` in their own
  terminal; you fix the test on main and commit it; `verify_red` (tasks
  already merged are now expected green, the rest red); `draft_check` if the
  project has it on;
  `lock_tests`; then `orchestrate` again. The new run keeps as merged every
  task whose tests the fix didn't touch, brings main into the stuck task's
  branch so it gets the fixed test while keeping its code, and carries on.
- **fix_regression** — a test fix would have broken other tests (wave 0, a
  merged task, a fixture they share, tests outside the plan). Nothing was
  applied: main and the lock are as they were. The rejected change is in
  `.worktrees/testfix-<id>` and `.pipeline/logs/<id>/testfix-N.diff`; show it.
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

## When a Test Is Blamed

A stuck task whose escalation hypothesis says `test — …` doesn't stop the
run at once. Between waves, with nothing else running, the orchestrator:

1. **Checks the test on an independent draft.** `draft_model` writes the task
   from the spec alone, in a copy of main without tests and without `.git`,
   and the locked tests run on it. If they pass, the test is satisfiable: no
   one touches it, and the worker gets another round, told that an honest
   implementation passes — the fault is in its code. A strong model that is
   sure the test is wrong can still be looking at a code bug that resets the
   very state the test reads; the draft settles that without a person.
2. **Only if the draft fails too,** asks `test_fix_model` (`claude -p`, no
   shell) to judge the test against the spec with `test-fix-prompt.md`: the
   spec and the plan's input → expected table are the source of truth;
   mechanics may be repaired; an expected value changes only where it
   contradicts the spec, citing the line; nothing is fitted to the current
   code.
3. **Accepts the repair only if the script agrees:** test files only, no
   file that steers how tests run, a spec line for any changed expectation,
   no fewer tests, and `verify_red` in the fixer's worktree — the repaired
   test still fails on the stub, every other task's tests are as they were.
4. **Relocks:** the fix and a lesson for `.pipeline/test-lessons.md` are
   committed to main, a new lock is made, the old one is kept as
   `tests-superseded/<sha>`, and the moved `tests-locked` is re-pinned —
   by the script, which is the only move the barrier accepts. The task runs
   again with the repaired test and its code kept.

Each round — a draft that passed or a repair — counts toward
`max_test_fixes` (2). The report records every `draft_checks` and
`test_fixes` entry, and the final review looks at each repair (below).
Workers, escalation and the fixer can't read the main checkout's
`.pipeline/logs` (a deny rule in their settings: the drafts are there);
escalation and the fixer get a copy of their task's logs instead.

Every problem status stops the run after its wave: the wave's other tasks
still finish and merge, later waves don't start (`not_started`), since they
were planned on top of what's missing.

## What Not to Do

- Don't merge, rebase or cherry-pick `task/*` branches yourself, and don't
  edit `report.json` statuses. Each skips a check the pipeline exists for.
- Don't touch tests, the lock, `pipeline.yaml` or the plan to get a task
  through. A wrong test is repaired by the orchestrator's test-fix step or,
  past it, through `unlock_tests`, run by your human partner; added fix
  tasks go through `lock_fix_tasks`.
- Don't kill a run to "speed it up" and restart it with changed settings
  mid-plan; `pipeline.yaml` is locked, and a resumed run uses the same one.

## Finish

When `orchestrate` exits 0:

1. **`final_verify`** — `check_lock` on main, the full test suite (the only
   full run in the pipeline: until the last wave lands, later waves' tests
   are red by design), and no worktrees left. It must exit 0; if it doesn't,
   what it prints is the next problem, not a formality.
2. **`hack_scan`** — a mechanical list of leads in the pipeline's diff,
   from the plan's *first* lock (so code merged before a relock is not
   skipped): test literals copied into production code, code that checks
   whether it runs under a test, swallowed exceptions, mocks outside the
   tests. Leads, not verdicts. It also lists every change the pipeline made
   to locked tests, with WHAT / WHY / SPEC / SELF-CHECK and the diff.
3. **The hack review** — dispatch a fresh reviewer on the most capable model
   with `hack-review-prompt.md` in this directory, filled with the spec, the
   plan, the `hack_scan` output and a per-task summary from `report.json`.
   Green tests prove the code passes the tests; this is where someone checks
   it does what the spec says. A model that wrote no line of this code reads
   it without the workers' momentum. It reviews each test repair separately:
   a repaired test that would let a broken implementation through is a
   LIKELY finding.

If the project has a `smoke.yaml` (the plan's smoke task), run the smoke
stage between `final_verify` and `hack_scan`, with superpowers:smoke —
`smoke_run` from this checkout. Its failures come back as fix tasks
through `lock_fix_tasks --smoke` (see Changes After the Final Step), with
their own budget, `max_smoke_rounds` in `smoke.yaml`. The scenarios are
under the test lock and closed to workers (they would fit the code to the
scenario instead of to the spec); a run on changed scenarios is not counted.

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

The way through is a round of fix tasks, and it needs no unlock:

1. Take every **LIKELY** finding of the review. For each, write the test
   that pins the fix and fails against the current code, in a new test file
   (read `.pipeline/test-lessons.md` first, as in superpowers:write-tests).
2. Add a task per fix to `plan.json`, all in one new last wave, each with
   `"fix": true`, its new test file as `tests`, and exactly the files the
   fix touches as `files` (they may overlap earlier tasks — those waves are
   done). Add a short `### Task N` section to the plan markdown too. Leave
   it uncommitted.
3. If the project has `draft_check: true`, run `draft_check <plan.json>` →
   `--clean` (the new tests must pass on a draft fix written without them).
   Then `lock_fix_tasks <plan.json>`. It refuses anything that isn't an
   addition — a changed locked test or task, a new `conftest.py`, a task
   outside the new wave, a fix test that already passes — then commits and
   relocks.
4. `orchestrate` (only the fix tasks run), `final_verify`, `hack_scan`, and
   the review again.

At most `max_fix_rounds` (2) such rounds; `lock_fix_tasks` refuses a third.
Then stop and give your human partner every finding still open. **SUSPECT**
and **NOTE** findings never become fix tasks on their own: they go to your
human partner at the end of every round, whatever happened to the LIKELY
ones.

**A failed smoke scenario** goes the same way, as a smoke fix round: for
each failure, a test on fakes that reproduces it and fails against the
current code; a fix task with `"fix": true` and `"smoke": "<scenario id>"`;
then `lock_fix_tasks --smoke <plan.json>`, `orchestrate`, `final_verify`,
`smoke_run`. These rounds count toward `max_smoke_rounds`, not
`max_fix_rounds`. A failure you can't reproduce on fakes, or a scenario that
is wrong itself, goes to your human partner instead.

A wrong *existing* test is not a fix task — it is what the test-fix step is
for while tasks run; after the end it goes through your human partner
(`unlock_tests`, edit, `verify_red`, `draft_check` if on, `lock_tests`; its task
becomes *reopened* and `orchestrate` reruns just that task).

Two exceptions keep this from being bureaucracy. Commits touching only
`non_code_files` (docs, `*.md` by default; the list is in `pipeline.yaml`)
pass `final_verify` as they are. And your human partner can accept one
specific commit with `approve_commit <sha>` in their terminal — their
call, after seeing what it changes; don't steer them there to save a cycle.

## Closing the Pipeline

When the review's findings are dealt with and `final_verify` passes, run
`close_pipeline`. In a project with a `smoke.yaml` it also wants the last
smoke run green, counted and made on main as it is now; only your human
partner can close without it (`close_pipeline --skip-smoke`, in their
terminal). It runs `final_verify` once more and, only if it passes,
archives the lock as `tests-archive/<plan>` and removes `tests-locked`. The
pipeline is then closed: the after-the-lock check no longer applies, and the
next feature in this repository goes through the whole thing again with its
own plan and its own lock. Close only when your human partner is done with
this plan — reopening means a new plan.