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

## Execution Mode Comes First

Settle how the plan will be executed before writing it, because the mode
decides the plan's form. Plans for subagent-driven or inline execution carry
real test code and, where it helps, implementation code. A plan for the TDD
pipeline carries no code at all (see "Plan Form for the TDD Pipeline"): its
workers read the plan, and code in it gets copied instead of written against
the tests — the strong model pays for the same code twice, and the tests stop
checking an independent implementation.

The mode is already known if your human partner named it, the spec says so,
or the repository has a `pipeline.yaml` (the pipeline was set up here). If
none of these holds, ask once, before writing — one line on what each mode
costs, as in the handoff below, and wait for the answer.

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

## The Smoke Task Comes First

If the spec has a Real-World Check section that isn't "not applicable", the
plan's first task — before any implementation, in every mode — is **Smoke
scenarios**, done with superpowers:smoke: `smoke_init`, `smoke.yaml`
(app_cmd, setup_cmd, ready_check, checks, allowed_hosts), the variable names
in `.env.smoke.example`, one scenario file per spec scenario under
`tests/smoke/`, anything the environment needs (a `docker-compose.smoke.yml`,
a login script for a user-client session), and `smoke_lock` as its last step.

It comes first because the scenarios have to be fixed before the code they
judge exists — written afterwards, they get written to what the code does,
and they stop checking what the user was promised. It also starts the slow
part early: the test bot, the second account and the staging database your
human partner has to provide.

The plan's last step is **Smoke run** — `smoke_run`, and what the smoke skill
says to do with failures in this plan's mode.

In `plan.json` the smoke task is in wave 0 (it writes shared ground), its
`tests` is empty — scenarios run only in `smoke_run`, never in the
pipeline's test runs — and its `files` lists `tests/smoke/`, `smoke.yaml`,
`.env.smoke.example`, `.smoke.lock`, `.gitignore`, `.claude/settings.json`
and the environment files it adds.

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
- **`fix`** (optional, `true`) marks a task added after the pipeline's final
  step to change already-merged code; superpowers:orchestrate describes
  that path. Plans written up front never need it. A fix task for a failed
  smoke scenario also carries **`smoke`**, the scenario's id.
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

## Plan Form for the TDD Pipeline

In the pipeline, write-tests turns the plan into locked tests on the
strongest model, and cheap workers then write the code until those tests
pass. The plan's job is the decisions both of them need — never the code
either of them writes. Each task carries:

````markdown
### Task N: [Component Name] (wave W)

**Files:** `calc/parser.py` (Test: `tests/test_parser.py`)

**Interfaces:**
- Consumes: `CalcError`, `DivisionByZeroError` from `calc/errors.py` (Task 1)
- Produces: `evaluate(text: str) -> int | float`

**Behavior:**
- Operators `+ - * /`, parentheses, unary sign; `*` and `/` bind tighter;
  left-associative. `/` is true division and returns `float`.
- Whitespace between tokens is ignored; anything else unknown is an error.

**Edge cases and errors** (exact type and message from the spec):
- empty or whitespace-only input → `ParseError("пустое выражение")`
- `1 / 0` → `DivisionByZeroError("деление на ноль")`
- result not finite → `CalcError("число слишком большое")`

**Test cases** (write-tests turns these into the locked tests):
| case | input | expected |
|---|---|---|
| precedence | `2 + 3*4` | `14` |
| parentheses | `(2 + 3)*4` | `20` |
| unary minus | `-3 + 1` | `-2` |
| empty | `"   "` | `ParseError("пустое выражение")` |
````

What stays out, and why:

- **No implementation code** — no bodies, no "minimal implementation" step.
  A worker that finds code in its task copies it. If the spec mandates an
  approach ("recursive descent", "no `eval`"), say it in words under
  Behavior; the worker writes the code.
- **No test code.** The test-case table holds the decisions — inputs and
  exact expected values from the spec; write-tests writes the code once, in
  the right files, with stubs. Code here would be written twice.
- **No TDD steps or commit steps.** The pipeline runs red, green and the
  commits itself.

The header's agentic-workers line becomes
`> **Executed by the TDD pipeline:** superpowers:write-tests, then superpowers:orchestrate. No code in this plan by design.`
The Review Focus inputs become rows in the owning task's test-case table.
`plan.json` is the same as for any plan. Signatures in Interfaces are the
only code-shaped lines, and they are exact.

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

**5. TDD pipeline plans: no code.** Search the plan for code blocks. Only
signatures in Interfaces and the JSON may remain; a function body or a test
function is a decision the tests or the worker should make — turn it back
into Behavior lines and test-case rows. Then check every Behavior and
Edge-case line has a test-case row that pins it; a rule with no row is one a
worker is free to skip.

**6. Real-World Check:** if the spec has one, the smoke task is Task 1, every
spec scenario has its scenario file in it, and the plan ends with Smoke run.

If you find issues, fix them inline. No need to re-review — just fix and move on. If you find a spec requirement with no task, add the task.

## Execution Handoff

The mode was settled before writing (see "Execution Mode Comes First"), so
this is a review gate, not a menu:

**"Plan complete and saved to `docs/superpowers/plans/<filename>.md` (+ `.plan.json`), written for <mode>. Please review it before we start."**

The modes, for the question asked up front:

**1. Subagent-Driven (recommended)** - I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** - Execute tasks in this session using executing-plans, batch execution with checkpoints

**3. TDD pipeline** - The plan holds interfaces, behavior and test cases, no code; I then write all the tests and lock them, and cheap workers implement wave by wave in parallel worktrees until a script sees the tests pass, with branches merged one by one behind checks

If your human partner switches to the TDD pipeline after a plan written
for option 1 or 2, rewrite its tasks in pipeline form first — handing a
plan full of code to the pipeline pays for that code again.

**If Subagent-Driven chosen:** use superpowers:subagent-driven-development —
fresh subagent per task, two-stage review.

**If Inline Execution chosen:** use superpowers:executing-plans — batch execution
with checkpoints.

**If TDD pipeline chosen:** use superpowers:write-tests — it writes and locks
the tests, then hands off to superpowers:orchestrate. It fits work whose
tasks are well pinned by tests; when much of a task's quality lives outside
what a test can check (UX, prose, architecture), say so when the mode is
being chosen and suggest option 1.
