---
name: requesting-code-review
description: Use when completing a substantial feature or before merging, to get a fresh-eyes review of a change set large enough that reading it yourself would crowd out the work
---

# Requesting Code Review

A reviewer that never saw the change being written catches things the author
can't: assumptions that felt obvious while building, and the gap between what
the plan asked for and what the code does. The value is the fresh context, not
the second opinion as such.

## Review it yourself or dispatch a reviewer

Both are real options, and the size of the change decides.

**Read it yourself** when the diff is small enough that reading it costs less
than briefing someone else — a few files, a contained change, work you can hold
in your head. This is the common case. Delegating here spends a full context
setup to save you a two-minute read.

**Dispatch a reviewer subagent** when the change is large enough that reading it
end-to-end would crowd out the work you still have to do, or when you've been
deep in the change long enough that your own reading has stopped being fresh.
Multi-file features and pre-merge passes over a long branch are the cases that
earn it.

If you're unsure, read it yourself — that's the cheaper mistake.

## When a review is worth doing at all

- Before merging to main
- After a feature large enough to have parts that interact
- When stuck: a reviewer briefed on the symptom sometimes sees it immediately
- After fixing a bug whose cause you never fully understood

Small, self-contained changes with passing tests don't need a separate review
step. The judgment call is whether anything in the change is load-bearing enough
that being wrong about it would be expensive.

## How to dispatch one

**1. Get the SHAs:**
```bash
BASE_SHA=$(git rev-parse HEAD~1)  # or origin/main
HEAD_SHA=$(git rev-parse HEAD)
```

**2. Dispatch a `general-purpose` subagent** using the template at
[code-reviewer.md](code-reviewer.md), filling in:

- `{DESCRIPTION}` — what you built
- `{PLAN_OR_REQUIREMENTS}` — what it was supposed to do
- `{BASE_SHA}` / `{HEAD_SHA}` — the range

Give it crafted context, not your session history: the reviewer should evaluate
the work product, not retrace your reasoning. Your thought process is exactly
what a fresh reader isn't supposed to have.

**3. Ask for coverage, not filtering.** A reviewer told "only report significant
issues" will investigate thoroughly, find real bugs, and then silently drop the
ones it judges below the bar — you lose findings you'd have wanted. Ask for
everything with a confidence and severity attached, and rank afterwards.

**4. Act on what comes back.** Fix what's real, in severity order. Push back with
reasoning where the reviewer is wrong — a review is input, not a verdict, and
reviewers misread code too. Where it's right, just fix it.

## Example

```
[Completed a multi-file feature: index verification and repair]

BASE_SHA=a7981ec  HEAD_SHA=3df7661

[Dispatch reviewer]
  DESCRIPTION: verifyIndex() and repairIndex(), 4 issue types
  PLAN_OR_REQUIREMENTS: Task 2 from docs/superpowers/plans/deployment-plan.md

[Returns]
  Important: no progress indication on long repairs
  Minor: magic number (100) as reporting interval
  Assessment: ready to proceed

[Fix the progress indication; note the constant; continue]
```

See the template at: [code-reviewer.md](code-reviewer.md)
