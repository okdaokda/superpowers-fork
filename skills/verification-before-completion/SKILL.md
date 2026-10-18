---
name: verification-before-completion
description: Use when about to claim work is complete, fixed, or passing, before committing or creating PRs - state results only from command output you actually ran and read, never from expectation
---

# Verification Before Completion

**Core principle:** report what the output said, not what you expect it to say.

This skill is about *evidence for claims*, not about extra checking. Modern models
already verify their own work as they go; adding re-checking passes on top burns
time without improving the result. What still fails is the reporting step —
stating "tests pass" from a run that happened three edits ago, or from confidence
rather than output. That is what this skill fixes.

## The claim rule

A claim about the state of the code needs output that shows that state, from a
run that reflects the current code.

If you're about to say a command passes, either you have its current output, or
you run it now. There's no third option where you reason your way to the answer —
the whole value of a test suite is that it reports facts you can't derive.

## What proves what

| Claim | What shows it | What doesn't |
|-------|---------------|--------------|
| Tests pass | Test output, 0 failures, current code | An earlier run, "should pass" |
| Linter clean | Linter output, 0 errors | Checking part of the tree |
| Build succeeds | Build exit 0 | Linter passing — it doesn't compile |
| Bug fixed | The original symptom, retested | Code changed, so presumably fixed |
| Regression test works | Seen to fail without the fix, pass with it | Passing once |
| Requirements met | Each one checked against the plan | Tests passing |

The pattern: each right-hand entry is a *different* fact that feels adjacent.
A linter that passes says nothing about whether the code compiles.

## How this reads in practice

Ran the suite, saw `34 passed`: **"All 34 tests pass."**

Ran it, saw two failures: **"32 of 34 pass; two failures in the auth module, both
on token expiry."** Reporting the failure is as complete an answer as reporting
success — an accurate partial result is finished work, a claim of success that
doesn't hold is not.

Haven't run it since the last edit: **run it, then report.**

For a regression test, the informative run is the one *without* the fix: a test
that passes before the fix isn't testing the fix. Revert, watch it fail, restore.

## Words that outrun the evidence

"Should work now", "that should do it", "looks correct", "seems fixed" — each
describes an expectation while reading as a result. If the evidence isn't there
yet, the honest version is shorter: say what you changed and that you haven't
run it.

## When you delegated

Take the subagent's report at face value and move on — re-deriving its work
costs as much as the delegation saved. Two exceptions worth a look: the report
claims a file changed (the diff is right there and cheap to confirm), or it
contradicts something you know. Routine audits of agents that reported success
are the expensive habit this skill is not asking for.

## Scope

This applies to statements about *verifiable state* — tests, builds, linters,
whether a bug is fixed, whether requirements are met. It is not a rule against
speaking normally. Describing what you did, what you expect, or what you're
uncertain about is fine, as long as expectation isn't dressed as result.
