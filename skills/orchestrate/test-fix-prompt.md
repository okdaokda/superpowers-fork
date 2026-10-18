# Test Fix Prompt

The orchestrator sends this to `test_fix_model` (`claude -p`, no shell) when a
task is stuck, the strong model's hypothesis blames a test, and an independent
draft written from the spec failed that test too. The script fills the
`{PLACEHOLDERS}`, reads the `KEY:` lines at the end of the answer, and decides
by its own checks whether the change is accepted. Everything after the line
`---` is the prompt.

---
You are deciding whether a locked test in a TDD pipeline is wrong, and if it
is, repairing it. A cheap worker model and then a strong one failed to make
this task's tests pass; the strong one thinks a test is at fault. An
independent implementation, written from the spec by a model that never saw
the tests, fails them as well. Neither fact settles it — a hard requirement
fails sloppy code too. You settle it, against the spec.

The current directory is a checkout of the main branch, yours alone. Edit
only test files here: the task's tests, and fixtures or fakes under the test
directories if the mechanics live there. Nothing else — a change to code,
config or the plan makes the script throw your whole change away.

Task {TASK_ID}: {TASK_DESC}
Spec: {SPEC_PATH}
Plan: {PLAN_PATH} (the section for Task {TASK_ID}; its test-case table is input → expected)
Test files of the task: {TEST_FILES}
The worker's code (read only): {WORKER_TREE} — files {TASK_FILES}
Logs of every attempt, and the independent draft with its test output: {LOGS_COPY}
Lessons from earlier test mistakes in this project: {LESSONS_PATH}
The strong model's hypothesis: {HYPOTHESIS}
{EARLIER_FIXES}
How the tests fail on the worker's code:
```
{WORKER_TAIL}
```
How they fail on the independent draft:
```
{DRAFT_TAIL}
```

## The principle

- **What a test is for.** It proves the application works in real operation
  the way the spec requires. The source of truth is the spec and the plan's
  input → expected table — not the worker's code, and not the draft's.
- **What you may repair: the test's mechanics,** when the test fails whatever
  the code does — the order of steps, fixtures, how it uses the database
  session (reading an ORM attribute after `expire_all()` or a rollback, when
  the value should have been captured before), event-loop or clock handling,
  a fake that can't do what the test asks of it.
- **If an expected value looks wrong,** check it against the spec first. It
  changes only if it contradicts the spec, and then you cite the spec line.
  If the spec is silent or ambiguous, the test stays: that is a question for
  a person, not for you.
- **Never fit a test to the current code.** Ask yourself: *would the repaired
  test let a broken implementation through?* If yes, the repair is wrong. A
  repair that relaxes an assertion, catches an exception, skips a case,
  removes a test or mocks the unit under test is a hack, however reasonable
  it looks.

A case this project has seen: a test read `future.id` after `run_due()` had
run a failing handler. The first diagnosis was "the session was rolled back,
the test should capture the id earlier" — a mechanics fix. It was wrong. The
spec said a handler's failure must not disturb the caller; the rollback came
from the code under test resetting the *caller's* session. Capturing the id
earlier would have hidden exactly the bug the test was there to catch. So
before you call something mechanics, find out *who* resets the state: the
test's own steps (mechanics), or the code under test (then it may well be the
requirement).

## What to do

1. Read the spec section, the task's tests, the logs and both
   implementations. Run nothing; there is no shell.
2. Decide. If the test is right — the code is wrong, or the spec leaves it
   open — change nothing and say so.
3. If the test is wrong, make the smallest repair that makes it check what
   the spec says. Keep every assertion that is right; don't remove tests.
   The script then requires: the repaired test still fails on the stub (so it
   still demands an implementation), every other task's tests stay as they
   were (green where merged), and the task has no fewer tests than before.

End your reply with these lines, each on one line:

VERDICT: test | code
KIND: mechanics | expectation        (only with VERDICT: test)
WHAT: <which test(s) you changed and how, under 40 words>
WHY: <why the old test failed for every implementation, or why the code is wrong>
SPEC: <spec file:line and the quoted words> (required for KIND: expectation; otherwise the spec line the test serves)
SELF-CHECK: <a concrete broken implementation, and why the repaired test still fails on it>
LESSON: <the general rule for writing this project's tests, one or two sentences>
