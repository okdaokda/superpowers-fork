---
name: writing-plans
description: Use when you have a spec or requirements for a multi-step task, before touching code
---

# Writing Plans

## Overview

Write implementation plans for a reader who is a capable developer but has no
context on this codebase, this toolset, or this problem domain — and who will
read one task in isolation, without the conversation that produced the plan.

That reader is why the plan carries exact file paths, exact signatures, real
test code, and the commands to run. Anything you leave implicit, they'll resolve
by guessing, and their guess will be reasonable and wrong in ways that only
surface three tasks later.

Write to that gap, not to a low opinion of the reader — the plan's job is to
transfer decisions you've already made, so they can spend their judgment on the
implementation instead of re-deriving your intent. DRY. YAGNI. TDD. Frequent
commits.

**Announce at start:** "I'm using the writing-plans skill to create the implementation plan."

**Context:** If working in an isolated worktree, it should have been created via the `superpowers:using-git-worktrees` skill at execution time.

**Save plans to:** `docs/superpowers/plans/YYYY-MM-DD-<feature-name>.md`
- (User preferences for plan location override this default)

## Scope Check

If the spec covers multiple independent subsystems, it should have been broken into sub-project specs during brainstorming. If it wasn't, suggest breaking this into separate plans — one per subsystem. Each plan should produce working, testable software on its own.

## File Structure

Before defining tasks, map out which files will be created or modified and what each one is responsible for. This is where decomposition decisions get locked in.

- Design units with clear boundaries and well-defined interfaces. Each file should have one clear responsibility.
- You reason best about code you can hold in context at once, and your edits are more reliable when files are focused. Prefer smaller, focused files over large ones that do too much.
- Files that change together should live together. Split by responsibility, not by technical layer.
- In existing codebases, follow established patterns. If the codebase uses large files, don't unilaterally restructure - but if a file you're modifying has grown unwieldy, including a split in the plan is reasonable.

This structure informs the task decomposition. Each task should produce self-contained changes that make sense independently.

## Task Right-Sizing

A task is the smallest unit that carries its own test cycle and is worth a
fresh reviewer's gate. When drawing task boundaries: fold setup,
configuration, scaffolding, and documentation steps into the task whose
deliverable needs them; split only where a reviewer could meaningfully
reject one task while approving its neighbor. Each task ends with an
independently testable deliverable.

## Step Granularity

A step is one action, small enough that its outcome is unambiguous — done or not
done, passed or failed. The TDD cycle is the usual shape:

- Write the failing test
- Run it, confirm it fails for the right reason
- Write the minimal implementation
- Run the tests, confirm they pass
- Commit

Spend the detail where the decision is: the exact test case, the exact
signature, the specific command. Mechanical consequences of those decisions
don't need their own steps — a plan that narrates every keystroke buries the
three lines that actually carried information.

## Plan Document Header

**Every plan MUST start with this header:**

```markdown
# [Feature Name] Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** [One sentence describing what this builds]

**Architecture:** [2-3 sentences about approach]

**Tech Stack:** [Key technologies/libraries]

## Global Constraints

[The spec's project-wide requirements — version floors, dependency limits,
naming and copy rules, platform requirements — one line each, with exact
values copied verbatim from the spec. Every task's requirements implicitly
include this section.]

---
```

## Task Structure

````markdown
### Task N: [Component Name]

**Files:**
- Create: `exact/path/to/file.py`
- Modify: `exact/path/to/existing.py:123-145`
- Test: `tests/exact/path/to/test.py`

**Interfaces:**
- Consumes: [what this task uses from earlier tasks — exact signatures]
- Produces: [what later tasks rely on — exact function names, parameter
  and return types. A task's implementer sees only their own task; this
  block is how they learn the names and types neighboring tasks use.]

- [ ] **Step 1: Write the failing test**

```python
def test_specific_behavior():
    result = function(input)
    assert result == expected
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/path/test.py::test_name -v`
Expected: FAIL with "function not defined"

- [ ] **Step 3: Write minimal implementation**

```python
def function(input):
    return expected
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/path/test.py::test_name -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tests/path/test.py src/path/file.py
git commit -m "feat: add specific feature"
```
````

## Machine-Readable Plan

Next to the markdown plan, save its machine-readable twin with the same
basename: `docs/superpowers/plans/YYYY-MM-DD-<feature-name>.plan.json`. The
markdown is for people and for an implementer reading one task; the JSON is
for scripts — the TDD pipeline runs and merges tasks from it, and a script
can't read intent out of prose. Write both from the same decisions, so they
never disagree.

```json
{
  "version": 1,
  "spec": "docs/superpowers/specs/2026-10-18-calc-design.md",
  "plan": "docs/superpowers/plans/2026-10-18-calc.md",
  "tasks": [
    {"id": "1", "wave": 0, "desc": "CalcError and the Number type",
     "files": ["calc/__init__.py", "calc/errors.py", "pyproject.toml"],
     "tests": ["tests/test_errors.py"]},
    {"id": "2", "wave": 1, "desc": "add/sub/mul/div; division by zero raises CalcError",
     "files": ["calc/ops.py"], "tests": ["tests/test_ops.py"]}
  ]
}
```

- **`id`** is the `N` of `### Task N`. It becomes the branch name `task/<id>`.
- **`desc`** is one or two sentences: what the task delivers, with the values
  the spec pins. A worker reads it next to the plan and spec, so it names the
  result, not the steps.
- **`tests`** are the task's test files — the same files its `Test:` lines
  name. They are how the pipeline decides the task is done, and they get
  locked before any worker starts, so they never appear in anyone's `files`.
- **`files`** is everything the task may change; a trailing `/` claims a whole
  directory. A worker that edits outside it gets its branch rejected, so list
  what the task really touches, including the module its tests import.
- **`wave`** orders the work. Wave 0 is the shared ground the rest stand on:
  interfaces, types, schemas, package `__init__.py` files, `pyproject.toml`
  and other dependency manifests, and the fake clients and fixtures that
  stand in for external services (LLM APIs, databases, HTTP) in the tests —
  those go under the test directory, so they are locked with the tests. It is written in full before any worker
  starts. Waves 1, 2, … run their tasks in parallel, each wave starting only
  after the previous one is merged, so a task goes in the first wave where
  everything it consumes already exists.

Two rules follow from parallel execution, and `plan_check` enforces both:
tasks of one wave never share a `files` entry (their merges would conflict by
construction), and shared files appear only in wave 0 (parallel workers would
race on them, and a worker adding a dependency changes every other task's
environment). If a task in a later wave seems to need a shared file, the
change belongs in wave 0 — move it there.

## No Placeholders

Every step must contain the actual content an engineer needs. These are **plan failures** — never write them:
- "TBD", "TODO", "implement later", "fill in details"
- "Add appropriate error handling" / "add validation" / "handle edge cases"
- "Write tests for the above" (without actual test code)
- "Similar to Task N" (repeat the code — the engineer may be reading tasks out of order)
- Steps that describe what to do without showing how (code blocks required for code steps)
- References to types, functions, or methods not defined in any task

## Self-Review

After writing the complete plan, look at the spec with fresh eyes and check the plan against it. This is a checklist you run yourself — not a subagent dispatch.

**1. Spec coverage:** Skim each section/requirement in the spec. Can you point to a task that implements it? List any gaps.

**2. Placeholder scan:** Search your plan for red flags — any of the patterns from the "No Placeholders" section above. Fix them.

**3. Type consistency:** Do the types, method signatures, and property names you used in later tasks match what you defined in earlier tasks? A function called `clearLayers()` in Task 3 but `clearFullLayers()` in Task 7 is a bug.

**4. JSON matches the markdown, and checks clean:** every `### Task N` has an
entry with the same files and tests, and

```bash
<this skill's base directory>/../orchestrate/scripts/bin/plan_check docs/superpowers/plans/<filename>.plan.json
```

exits 0. It checks what a read-through misses: overlapping files within a
wave, a test file listed as editable, a shared file outside wave 0.

If you find issues, fix them inline. No need to re-review — just fix and move on. If you find a spec requirement with no task, add the task.

## Execution Handoff

After saving the plan, offer execution choice:

**"Plan complete and saved to `docs/superpowers/plans/<filename>.md` (+ `.plan.json`). Three execution options:**

**1. Subagent-Driven (recommended)** - I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** - Execute tasks in this session using executing-plans, batch execution with checkpoints

**3. TDD pipeline** - I write all the tests now and lock them; then cheap workers implement wave by wave in parallel worktrees until a script sees the tests pass, and branches merge one by one behind checks

**Which approach?"**

**If Subagent-Driven chosen:** use superpowers:subagent-driven-development —
fresh subagent per task, two-stage review.

**If Inline Execution chosen:** use superpowers:executing-plans — batch execution
with checkpoints.

**If TDD pipeline chosen:** use superpowers:write-tests — it writes and locks
the tests, then hands off to superpowers:orchestrate. It fits plans whose
tasks are well pinned by tests; when much of a task's quality lives outside
what a test can check (UX, prose, architecture), say so and suggest option 1.
