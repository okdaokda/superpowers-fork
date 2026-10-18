---
name: systematic-debugging
description: Use when encountering any bug, test failure, or unexpected behavior, before proposing fixes
---

# Systematic Debugging

## Overview

**Core principle:** find the root cause before proposing a fix.

A fix aimed at a symptom you haven't traced is a guess, and guesses have a
specific failure mode: they sometimes work. A guess that works teaches you
nothing about the system and leaves the actual cause in place to resurface
somewhere else, now harder to find because the obvious symptom is gone.

Investigation is also usually the faster route, which is why the pressure to
skip it is worth resisting exactly when it's strongest. Guess-and-check feels
quick because each iteration is quick, but iterations are unbounded — you can
spend an afternoon on a bug that an hour of tracing would have closed.

## When to Use

Use for ANY technical issue:
- Test failures
- Bugs in production
- Unexpected behavior
- Performance problems
- Build failures
- Integration issues

The conditions that most tempt you to skip it are the ones where it pays best:

- Under time pressure — guessing is fastest per attempt and slowest overall
- When "just one quick fix" looks obvious — obvious fixes to untraced bugs are
  where the afternoon goes
- After a fix that didn't work — the second guess inherits the first one's wrong
  model of the system
- When you don't fully understand the issue — which is the normal state at the
  start, and the thing Phase 1 is for

## The Four Phases

The phases are ordered because each one's output is the next one's input: you
can't compare against a working example until you know what broke, and you can't
form a testable hypothesis until you've seen the difference. Skipping ahead
means working from an assumption where you could have had a fact.

How much each phase costs varies enormously — on a clear stack trace, Phase 1 is
reading it. The order is what matters, not the ceremony.

### Phase 1: Root Cause Investigation

**BEFORE attempting ANY fix:**

1. **Read Error Messages Carefully**
   - Don't skip past errors or warnings
   - They often contain the exact solution
   - Read stack traces completely
   - Note line numbers, file paths, error codes

2. **Reproduce Consistently**
   - Can you trigger it reliably?
   - What are the exact steps?
   - Does it happen every time?
   - If not reproducible → gather more data, don't guess

3. **Check Recent Changes**
   - What changed that could cause this?
   - Git diff, recent commits
   - New dependencies, config changes
   - Environmental differences

4. **Gather Evidence in Multi-Component Systems**

   **WHEN system has multiple components (CI → build → signing, API → service → database):**

   **BEFORE proposing fixes, add diagnostic instrumentation:**
   ```
   For EACH component boundary:
     - Log what data enters component
     - Log what data exits component
     - Verify environment/config propagation
     - Check state at each layer

   Run once to gather evidence showing WHERE it breaks
   THEN analyze evidence to identify failing component
   THEN investigate that specific component
   ```

   **Example (multi-layer system):**
   ```bash
   # Layer 1: Workflow
   echo "=== Secrets available in workflow: ==="
   echo "IDENTITY: ${IDENTITY:+SET}${IDENTITY:-UNSET}"

   # Layer 2: Build script
   echo "=== Env vars in build script: ==="
   env | grep IDENTITY || echo "IDENTITY not in environment"

   # Layer 3: Signing script
   echo "=== Keychain state: ==="
   security list-keychains
   security find-identity -v

   # Layer 4: Actual signing
   codesign --sign "$IDENTITY" --verbose=4 "$APP"
   ```

   **This reveals:** Which layer fails (secrets → workflow ✓, workflow → build ✗)

5. **Trace Data Flow**

   **WHEN error is deep in call stack:**

   See `root-cause-tracing.md` in this directory for the complete backward tracing technique.

   **Quick version:**
   - Where does bad value originate?
   - What called this with bad value?
   - Keep tracing up until you find the source
   - Fix at source, not at symptom

### Phase 2: Pattern Analysis

**Find the pattern before fixing:**

1. **Find Working Examples**
   - Locate similar working code in same codebase
   - What works that's similar to what's broken?

2. **Compare Against References**
   - If implementing pattern, read reference implementation COMPLETELY
   - Don't skim - read every line
   - Understand the pattern fully before applying

3. **Identify Differences**
   - What's different between working and broken?
   - List every difference, however small
   - Don't assume "that can't matter"

4. **Understand Dependencies**
   - What other components does this need?
   - What settings, config, environment?
   - What assumptions does it make?

### Phase 3: Hypothesis and Testing

**Scientific method:**

1. **Form Single Hypothesis**
   - State clearly: "I think X is the root cause because Y"
   - Write it down
   - Be specific, not vague

2. **Test Minimally**
   - Make the SMALLEST possible change to test hypothesis
   - One variable at a time
   - Don't fix multiple things at once

3. **Verify Before Continuing**
   - Did it work? Yes → Phase 4
   - Didn't work? Form NEW hypothesis
   - DON'T add more fixes on top

4. **When You Don't Know**
   - Say "I don't understand X"
   - Don't pretend to know
   - Ask for help
   - Research more

### Phase 4: Implementation

**Fix the root cause, not the symptom:**

1. **Create Failing Test Case**
   - Simplest possible reproduction
   - Automated test if possible
   - One-off test script if no framework
   - MUST have before fixing
   - Use the `superpowers:test-driven-development` skill for writing proper failing tests

2. **Implement Single Fix**
   - Address the root cause identified
   - ONE change at a time
   - No "while I'm here" improvements
   - No bundled refactoring

3. **Verify Fix**
   - Test passes now?
   - No other tests broken?
   - Issue actually resolved?
   - Use the `superpowers:verification-before-completion` skill before claiming success

4. **If Fix Doesn't Work**
   - STOP
   - Count: How many fixes have you tried?
   - If < 3: Return to Phase 1, re-analyze with new information
   - **If ≥ 3: STOP and question the architecture (step 5 below)**
   - DON'T attempt Fix #4 without architectural discussion

5. **If 3+ Fixes Failed: Question Architecture**

   **Pattern indicating architectural problem:**
   - Each fix reveals new shared state/coupling/problem in different place
   - Fixes require "massive refactoring" to implement
   - Each fix creates new symptoms elsewhere

   **STOP and question fundamentals:**
   - Is this pattern fundamentally sound?
   - Are we "sticking with it through sheer inertia"?
   - Should we refactor architecture vs. continue fixing symptoms?

   **Discuss with your human partner before attempting more fixes**

   This is NOT a failed hypothesis - this is a wrong architecture.

## Signs you've left the process

These thoughts share a shape: each one proposes acting on a belief you haven't
tested, while feeling like a decision rather than a guess.

- "It's probably X, let me fix that"
- "Quick fix for now, investigate later"
- "Just try changing X and see if it works"
- "I don't fully understand it but this might work"
- "The reference pattern says X, but I'll adapt it differently"
- Listing "the main problems" before tracing anything

The tell is that you could not say *why* the fix would work, only that it might.
That's the moment to go back to Phase 1 — not as a penalty, but because the
investigation is the thing that would turn the guess into a decision.

Two more that indicate something different, and worse:

- **A third fix attempt after two failed**
- **Each fix surfacing a new problem somewhere else**

Those aren't failures of process discipline; they're evidence the architecture
is wrong (see Phase 4.5). More attempts won't converge.

## What your human partner says when you've drifted

These read as questions but function as redirections — they're what someone says
when they can see you working from an assumption:

- "Is that not happening?" — you asserted something you haven't checked
- "Will it show us…?" — the situation needed evidence gathering, not a fix
- "Stop guessing" — literal; the fixes are outrunning the understanding
- "Ultra-think this" — the problem is at the level of fundamentals
- "We're stuck?" — said with frustration, this means the approach isn't working

Any of them is a reason to go back to Phase 1, and usually a sign the human can
see something about the shape of the problem that you can't yet.

## Two arguments that sound right

**"This one is simple, the process is overkill."** The process scales to the bug:
on a simple bug, Phase 1 is reading the error and Phase 2 is noticing what
changed. What you skip when you skip it isn't ceremony, it's the step where you
find out the bug wasn't what you thought.

**"It's an emergency, there's no time."** Investigation has a bounded cost;
guess-and-check doesn't. Under real time pressure the systematic route is the
one that finishes, which is why this is worth remembering precisely when it
feels wrong.

## Quick Reference

| Phase | Key Activities | Success Criteria |
|-------|---------------|------------------|
| **1. Root Cause** | Read errors, reproduce, check changes, gather evidence | Understand WHAT and WHY |
| **2. Pattern** | Find working examples, compare | Identify differences |
| **3. Hypothesis** | Form theory, test minimally | Confirmed or new hypothesis |
| **4. Implementation** | Create test, fix, verify | Bug resolved, tests pass |

## When Process Reveals "No Root Cause"

If systematic investigation reveals issue is truly environmental, timing-dependent, or external:

1. You've completed the process
2. Document what you investigated
3. Implement appropriate handling (retry, timeout, error message)
4. Add monitoring/logging for future investigation

**But:** 95% of "no root cause" cases are incomplete investigation.

## Supporting Techniques

These techniques are part of systematic debugging and available in this directory:

- **`root-cause-tracing.md`** - Trace bugs backward through call stack to find original trigger
- **`defense-in-depth.md`** - Add validation at multiple layers after finding root cause
- **`condition-based-waiting.md`** - Replace arbitrary timeouts with condition polling
