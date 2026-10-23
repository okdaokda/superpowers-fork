---
name: write-tests
description: Use when an approved plan with a .plan.json is to be executed through the TDD pipeline — writes wave 0 in full and the tests for every later task, proves those tests fail for the right reason, and locks them before any worker starts.
---

# Write Tests

## Overview

In the TDD pipeline the tests are the specification the workers are held to.
Workers run on a cheaper model and stop the moment a script sees their tests
pass, so they will build exactly what the tests accept — no more. A gap in a
test becomes a gap in the program; a test that a hardcoded value satisfies
gets a hardcoded value. That is why this skill runs in the main session on
the strongest model, and why it writes no implementation: the tests have to
stand on the spec alone.

The output is a locked commit: wave 0 complete and green, every later task's
tests present and red for the right reason, stubs that let them import, and
`.tests.lock` recording the hash of every test file. From there
superpowers:orchestrate takes over.

**Announce at start:** "I'm using the write-tests skill to write and lock the tests."

The scripts named below live in `../orchestrate/scripts/bin/` relative to
this skill's base directory; run them from the target repository's root.
Each decides by exit code — 0 means passed — and you go by the exit code,
not by your reading of the output.

## Before Writing

You need the spec, the plan, and its `.plan.json` (from
superpowers:writing-plans). Run `plan_check <plan.json>` first; a plan that
fails it would fail later anyway, after workers have spent money on it.

Work on the main branch with a clean tree — `lock_tests` commits everything
this skill produces and refuses to lock around unrelated changes.

**Read `.pipeline/test-lessons.md` before writing a test.** It is this
project's record of tests that turned out wrong — found on a draft before a
lock, or repaired by the orchestrator after one — each with the rule that
would have prevented it. The mistakes in it are the ones this project's
stack makes easy (the first entry: reading an ORM object's attribute after
the session expired it), so they are the ones you are most likely to repeat.
When you find another test error, add an entry: what went wrong, and the
general rule.

**If the project has no `pipeline.yaml`,** run `pipeline_init`. It writes
the config from a commented example, copies the guard hook that keeps
workers away from the tests into `.pipeline/bin/`, wires it into
`.claude/settings.json`, and commits those. Then show your human partner
`test_cmd` and `setup_cmd` and confirm them: they are the one thing in this
skill a script cannot check for you, and every later verdict runs through
them. After the lock the config can only change through `unlock_tests`,
which needs a human at a terminal.

## Wave 0: Write It Whole

Wave 0 is the ground the other waves stand on — interfaces, types, schemas,
package `__init__.py` files, `pyproject.toml` and other dependency manifests.
Write it completely, with its tests, and make those tests pass. It does not
go through workers: every later task consumes it, so it is where a strong
model's care pays off most, and workers are not allowed to touch shared
files at all. If the project needs a new dependency, add it here and make
sure `setup_cmd` installs it — workers can't.

Fakes for external services belong to wave 0 as well — see the next section.

**The smoke task, if the plan has one** (the spec's Real-World Check), is
wave 0 too, and you write it whole the same way, with superpowers:smoke:
`smoke_init`, `smoke.yaml`, `.env.smoke.example`, a scenario file per spec
scenario under `tests/smoke/`, and `smoke_lock` before `lock_tests`. The
scenarios are not red tests: they never run in `verify_red`, `lock_tests`
or a worker's run (their conftest keeps them out without `TDD_SMOKE=1`),
only in `smoke_run` after `final_verify`. They still sit under `test_dirs`,
so `lock_tests` locks them with the rest, and workers can't read them —
a worker that saw the scenario would fit its code to it instead of to the
spec. You can't run them now either; the app isn't written. Write them from
the spec's scenarios, exactly as a user would go through them.

## Waves 1+: Tests and Stubs Only

For each task, write its tests into exactly the files its `tests` lists:
every row of the task's test-case table, every Behavior and Edge-case line,
with the spec's exact values. The plan deliberately holds no test code — the
table is the decision, the code is yours to write once. Then add stubs in the task's own
`files` so the tests import: the real signatures, bodies that
`raise NotImplementedError`. Stubs carry no logic, not even the easy part —
a stub that already returns the right answer for one case turns that
case's test green and leaves nothing for the worker to prove.

The stub's exception is how `verify_red` tells "not implemented yet" from
"this test is broken": a red test must fail with one of `red_exceptions`.
A failure with anything else — `ImportError`, `TypeError` from a wrong
signature, `AttributeError` from a typo — means the test would stay red
however good the implementation, and a worker would burn its iterations
against it.

What makes a test hold up against a worker optimizing for green, beyond
superpowers:test-driven-development's `writing-good-tests.md`:

- **Several inputs per behavior,** with hand-derived expected values. One
  input invites `return 7`; three different ones need the real logic.
- **The exact exception type** in `pytest.raises(CalcError)`.
  `pytest.raises(Exception)` is satisfied by the stub's
  `NotImplementedError` — `verify_red` will catch it as green, but it is
  cheaper not to write it.
- **The spec's boundary values** and the plan's Review Focus inputs: empty,
  zero, negative, huge, malformed. Workers won't add cases nobody asked for.
- **Behavior through the public interface,** not internals the worker is
  free to shape differently. Never mock the unit under test or its own
  helpers: a test that replaces the code it checks passes whatever the
  worker writes. (External services are the opposite case — next section.)
- **Independent of order and names:** no test that passes only after
  another ran, nothing keyed on a test's name.

## Computed Expectations: Check Them Against a Throwaway Reference

When a task computes something — dates, money, parsing, scheduling,
anything where the expected value takes arithmetic to get — your
hand-derived literals are where the suite is most likely to be wrong, and a
wrong expected value is the one mistake the pipeline can't recover from on
its own: the worker can never satisfy it, the strong model burns its turns,
and the task ends stuck on a test you wrote. So check the values before the
lock.

Write a reference implementation the dumb way — brute force, the most
literal reading of the spec, no cleverness and no speed — and compare its
answers with the literals in your tests. Where they disagree, go back to
the spec and work that case out by hand: either your literal was wrong
(fix the test), or the reference misread the spec (fix your understanding,
and maybe the plan's wording). Agreement is evidence; neither side is the
oracle.

The reference never enters the repository. Write it in a temporary
directory outside the project (your scratchpad, or `mktemp -d`), and delete
it before `lock_tests`:

- the tests keep literal values, never values computed by a helper — an
  expectation computed by code passes whatever that code does, and a
  reference shipped with the tests is exactly such code;
- a worker that found it would import it or copy it, and the pipeline would
  merge your shortcut rather than an implementation checked against the
  spec.

`lock_tests` refuses to lock around unrelated files, so a reference left at
the project root is caught — but one left under the test directory counts
as part of the tests and would be locked in with them. Don't rely on the
script; remove it yourself.

## External Services: Fakes Are Part of Wave 0

Anything that leaves the process — an LLM API, a database, HTTP calls to a
marketplace, the clock, the filesystem outside a temp dir — gets faked in
the tests, always. A worker's test run must not spend money, hit rate
limits, depend on the network, or pass because a live service happened to
answer the way the test hoped. Faking these is not the mock warning above:
there the mock replaces the code being checked; here it replaces the world
around it.

The fakes are written in full in wave 0, together with the interface they
stand in for:

- **The interface first.** The code under test receives the client (a
  constructor argument, a parameter, a factory the test can set), typed by
  a protocol or base class defined in wave 0. If the code reached for a
  global client or a module-level `requests.get`, the only way to test it
  would be patching internals — which is mocking the unit under test.
- **Fakes with behavior, not just canned returns.** A fake client records
  the calls it got, returns scripted responses, and can be told to fail
  (timeout, 429, malformed body) so the error paths in the spec get tests.
  Tests assert on the code's behavior and on what it sent to the fake.
- **They live under `test_dirs`** — e.g. `tests/fakes/`, fixtures in
  `tests/conftest.py`. That is what puts them in the lock: `lock_tests`
  hashes everything under `test_dirs` and in `protected`, and a worker who
  could edit the fake could make it return whatever its code needs. A fake
  that has to live elsewhere goes into `protected` in `pipeline.yaml`
  before the lock.
- **No real credentials anywhere in them,** not even "test" keys: the
  fakes are committed, and a key that reaches a commit has to be revoked.

## Prove Red, Then Passable, Then Lock

```bash
verify_red <plan.json>
```

It runs every test and exits 1 with a list of problems if any wave 1+ test
passes or is skipped, fails with an exception outside `red_exceptions`,
errors during collection, or if a task has no collected tests; wave 0 tests
must pass. Fix the test (or the stub) the line points at and run it again
until it exits 0. When a test is green against a stub, the test doesn't
constrain the behavior — tighten it rather than weakening the stub.

verify_red has a blind spot: a test that fails on *every* implementation.
Reading an ORM attribute after `expire_all()`, awaiting on the wrong loop, a
fixture that can't do what the test asks — the stub raises
`NotImplementedError` before the test reaches the broken line, so the test
looks properly red. It is found only by running it on real code, and there is
none yet.

The orchestrator catches such a test after the fact: a task stuck on it gets
an independent draft, then a test fix and a relock (superpowers:orchestrate).
That costs a worker's iterations and an escalation first, for that one task.
`draft_check` catches it before the lock, for every task, at the price of a
draft per task. It is off by default (`draft_check: false` in
`pipeline.yaml`). Suggest turning it on to your human partner — it is set
before the lock, since `pipeline.yaml` is locked too — when:

- **the tests touch a database, sessions or transactions** — expiry,
  rollbacks, lazy loading, commits between steps: the mechanics that break
  a test for every implementation live here;
- **the tests share state** — fixtures with a scope wider than a test,
  module-level singletons, an event loop or clock several tests use, fakes
  that keep records between calls;
- **`.pipeline/test-lessons.md` already holds several entries** — this
  project's tests have gone wrong before, and a draft per task is cheaper
  than a stuck task per mistake.

For pure computation with hand-checked literals (see the reference check
above) it rarely pays. With it on:

```bash
draft_check <plan.json>
```

It copies the project to a temp directory outside the repository — without
the tests, without conftest files and without `.git`, so the tests can't be
recovered from history — and has `draft_model` (Sonnet by default) write
each unimplemented task from the spec and the plan alone, wave by wave, with
reading anywhere in the main checkout denied. Then it runs your tests on
those drafts. A draft that never saw a test passing it is evidence the test
asks for what the spec asks for; exit 0 means every task's tests passed.

A failing test on a draft is your call, against the spec, test by test:

- **The test is wrong** — it fails whatever the code does, or expects
  something the spec doesn't say. Fix it in the repo, and add the lesson to
  `.pipeline/test-lessons.md`.
- **The draft is wrong** — it misread the spec or cut a corner. Fix the
  draft in the copy (the path is in the output) the way the spec says, never
  by matching the test's literals: the draft only has to show an honest
  implementation can pass, and one bent to the test shows nothing.

Then `draft_check <plan.json> --rerun` (same drafts, current tests) until it
exits 0, and `draft_check --clean` to delete the copy. `lock_tests` refuses
without a passing check whose test hashes match what it locks, and while the
copy exists — code written from the spec is still code a worker could copy.
Once it is on, switching it off to get past a failing check is not a
shortcut you take: it is your human partner's call, and the failing test is
the thing to look at.

```bash
lock_tests <plan.json>
```

It records the sha256 of every test file and protected file in
`.tests.lock`, commits that with the tests, stubs, wave 0 and
`pipeline.yaml`, and tags the commit `tests-locked`. From here
`check_lock` compares any branch against that tag, and the orchestrator
rejects a branch that changed, added or removed a test.

If a test turns out wrong after the lock, you don't unlock it. The
orchestrator handles it: when a task is stuck and the strong model blames a
test, it first runs that test on a fresh independent draft, and only if the
draft fails it too does a test fixer repair the test — under checks the
script makes (only test files change, the test still fails on the stub,
nobody else's tests break, no test is removed), after which the script
relocks and the task runs again. superpowers:orchestrate describes it. What
a model must not do is change a locked test itself: a model that can edit
its own tests can always make them pass, which is why every such change goes
through that machinery or through your human partner's `unlock_tests` (it
insists on a person at a terminal). Mid-plan, after some tasks merged,
`verify_red` expects those tasks' tests to pass and the rest to stay red, so
a relock works on a half-built plan.

## Hand Off

Report in a few lines: tests per task (the `lock_tests` summary), what wave
0 delivered, which tasks' expected values you checked against a throwaway
reference (and that it is deleted), whether `draft_check` ran and what it found — each test
that failed on a draft, whether the test or the draft was wrong, the lessons
you added — and anything in the spec you could not pin with a test — those
are the places a worker's result needs a human look. Then use
superpowers:orchestrate.
