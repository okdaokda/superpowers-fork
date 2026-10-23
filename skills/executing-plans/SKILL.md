---
name: executing-plans
description: Use when you have a written implementation plan to execute in a separate session with review checkpoints
---

# Executing Plans

## Overview

Load plan, review critically, execute all tasks, report when complete.

**Announce at start:** "I'm using the executing-plans skill to implement this plan."

**Note:** Tell your human partner that Superpowers works much better with access to subagents (Claude Code, Codex CLI, Codex App, Copilot CLI, and Gemini CLI all qualify; see the per-platform tool refs in `../using-superpowers/references/`). If subagents are available, use superpowers:subagent-driven-development instead of this skill.

## The Process

### Step 1: Load and Review Plan
1. Ensure an isolated workspace: use superpowers:using-git-worktrees to create one or verify the existing one
2. Read plan file
3. Review critically - identify any questions or concerns about the plan
4. If concerns: Raise them with your human partner before starting
5. If no concerns: Create todos for the plan items and proceed

### Step 2: Execute Tasks

For each task: mark it in progress, work through its steps, run the verifications
it specifies, mark it complete.

Follow the plan's steps as written. Where the plan gives exact values, test cases,
or signatures, those are decisions already made — reproduce them rather than
improvising equivalents, because later tasks were written against them.

Where you find something the plan got wrong — a step that can't work, an
interface that doesn't exist, an approach the codebase forecloses — that's
information the plan's author didn't have. Say so and stop; don't quietly
substitute your own approach, and don't force the broken step through.

### Step 3: Complete Development

If the plan has a smoke task (the spec's Real-World Check), run the smoke
stage first, with superpowers:smoke. For each failed scenario: reproduce it
with an ordinary test on fakes, fix it, run the suite, then `smoke_run`
again — at most `max_smoke_rounds` rounds, then bring the open failures to
your human partner. A failed scenario is never fixed by editing it.

After all tasks are complete and verified, and the smoke run is green, use
superpowers:finishing-a-development-branch to verify tests, present the
integration options, and carry out the choice.

## When to stop and ask

Stop when you hit something the plan can't answer: a missing dependency, an
instruction you can't interpret with confidence, a verification that keeps
failing, or a gap that blocks starting at all.

The reason to stop rather than improvise is specific to executing a plan. A
guess here doesn't just risk being wrong — it silently changes the assumptions
the *remaining* tasks were written against, and the mismatch surfaces several
tasks later, where it's expensive to trace back.

Go back to Step 1 when the plan itself changes, or when the approach turns out
to need rethinking rather than patching.

## Ground rules

- Review the plan critically before starting, not while executing
- Reproduce the plan's exact values; flag what looks wrong instead of correcting
  it silently
- Run the verifications the plan specifies
- Use the skills the plan references
- Don't start implementation on main or master without your human partner's
  explicit consent
