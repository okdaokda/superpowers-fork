---
name: subagent-driven-development
description: Use when executing implementation plans with independent tasks in the current session
---

# Subagent-Driven Development

Execute a plan by dispatching a fresh implementer subagent per task, reviewing the work as it lands, and running a broad whole-branch review at the end.

**Why subagents:** You delegate tasks to specialized agents with isolated context. By precisely crafting their instructions and context, you ensure they stay focused and succeed at their task. They should never inherit your session's context or history — you construct exactly what they need. This also preserves your own context for coordination work.

**Core principle:** Fresh subagent per task + review scaled to what the task carries + broad final review = high quality without paying reviewer cost on trivia

**When the machinery is worth its cost.** Every dispatch here — implementer, reviewer, each fix round — pays for a subagent to rebuild context from nothing, work, and report back, and then for you to read the report. Across a plan that adds up to more than the implementation itself. It buys something real: your context stays clean enough to coordinate a long plan without losing the thread, and each task gets read by something that didn't write it.

That trade wins when the plan has several substantial, independent tasks — the case this skill is built for. It loses on a short plan of small tasks, where the dispatch overhead exceeds the work and you would have finished before the first reviewer reported. If the whole plan is two or three tasks you could implement directly in a handful of tool calls, implement them directly and use superpowers:requesting-code-review at the end. Choosing that is not skipping the process; it's the process telling you which mode fits.

**Narration:** between tool calls, narrate at most one short line — the
ledger and the tool results carry the record.

**Continuous execution:** Do not pause to check in with your human partner between tasks. Execute all tasks from the plan without stopping. The only reasons to stop are: BLOCKED status you cannot resolve, ambiguity that genuinely prevents progress, or all tasks complete. "Should I continue?" prompts and progress summaries waste their time — they asked you to execute the plan, so execute it.

## When to Use

```dot
digraph when_to_use {
    "Have implementation plan?" [shape=diamond];
    "Tasks mostly independent?" [shape=diamond];
    "Stay in this session?" [shape=diamond];
    "subagent-driven-development" [shape=box];
    "executing-plans" [shape=box];
    "Manual execution or brainstorm first" [shape=box];

    "Have implementation plan?" -> "Tasks mostly independent?" [label="yes"];
    "Have implementation plan?" -> "Manual execution or brainstorm first" [label="no"];
    "Tasks mostly independent?" -> "Stay in this session?" [label="yes"];
    "Tasks mostly independent?" -> "Manual execution or brainstorm first" [label="no - tightly coupled"];
    "Stay in this session?" -> "subagent-driven-development" [label="yes"];
    "Stay in this session?" -> "executing-plans" [label="no - parallel session"];
}
```

**vs. Executing Plans (parallel session):**
- Same session (no context switch)
- Fresh subagent per task (no context pollution)
- Tests every task; reviewer on the ones that carry risk, batched on the ones that don't; broad review at the end
- Faster iteration (no human-in-loop between tasks)

## The Process

```dot
digraph process {
    rankdir=TB;

    subgraph cluster_per_task {
        label="Per Task";
        "Dispatch implementer subagent (./implementer-prompt.md)" [shape=box];
        "Implementer asks questions?" [shape=diamond];
        "Answer questions, provide context" [shape=box];
        "Implementer implements, tests, commits, self-reviews" [shape=box];
        "Load-bearing, risky, substantial, or surprising?" [shape=diamond];
        "Ledger: complete, review pending; carry range into next package" [shape=box];
        "Generate review package (from earliest unreviewed BASE), dispatch task reviewer (./task-reviewer-prompt.md)" [shape=box];
        "Spec ✅ and quality approved?" [shape=diamond];
        "Finding conflicts with plan text?" [shape=diamond];
        "Ask human partner which governs" [shape=box];
        "Fix round R of 3: R≤2 resume implementer; R=3 fresh implementer, more capable model" [shape=box];
        "Dispatch scoped re-review (./re-review-prompt.md)" [shape=box];
        "All findings addressed?" [shape=diamond];
        "R = 3?" [shape=diamond];
        "Adjudicate each open finding" [shape=box];
        "Any load-bearing finding?" [shape=diamond];
        "STOP: report BLOCKED to human partner" [shape=box];
        "Park findings in ledger with rulings" [shape=box];
        "Append completion to ledger, mark todo complete" [shape=box];
    }

    "Setup: worktree, ledger check, read plan, pre-flight review" [shape=box];
    "More tasks remain?" [shape=diamond];
    "Dispatch final code reviewer (../requesting-code-review/code-reviewer.md)" [shape=box];
    "Final findings? ONE fix dispatch, one scoped re-review, adjudicate residuals" [shape=box];
    "Final review clean: delete this plan's workspace" [shape=box];
    "Use superpowers:finishing-a-development-branch" [shape=box style=filled fillcolor=lightgreen];

    "Setup: worktree, ledger check, read plan, pre-flight review" -> "Dispatch implementer subagent (./implementer-prompt.md)";
    "Dispatch implementer subagent (./implementer-prompt.md)" -> "Implementer asks questions?";
    "Implementer asks questions?" -> "Answer questions, provide context" [label="yes"];
    "Answer questions, provide context" -> "Implementer implements, tests, commits, self-reviews";
    "Implementer asks questions?" -> "Implementer implements, tests, commits, self-reviews" [label="no"];
    "Implementer implements, tests, commits, self-reviews" -> "Load-bearing, risky, substantial, or surprising?";
    "Load-bearing, risky, substantial, or surprising?" -> "Generate review package (from earliest unreviewed BASE), dispatch task reviewer (./task-reviewer-prompt.md)" [label="yes - review now"];
    "Load-bearing, risky, substantial, or surprising?" -> "Ledger: complete, review pending; carry range into next package" [label="no - small, green, nothing downstream"];
    "Ledger: complete, review pending; carry range into next package" -> "More tasks remain?";
    "Generate review package (from earliest unreviewed BASE), dispatch task reviewer (./task-reviewer-prompt.md)" -> "Spec ✅ and quality approved?";
    "Spec ✅ and quality approved?" -> "Append completion to ledger, mark todo complete" [label="yes"];
    "Spec ✅ and quality approved?" -> "Finding conflicts with plan text?" [label="no"];
    "Finding conflicts with plan text?" -> "Ask human partner which governs" [label="yes"];
    "Ask human partner which governs" -> "Fix round R of 3: R≤2 resume implementer; R=3 fresh implementer, more capable model";
    "Finding conflicts with plan text?" -> "Fix round R of 3: R≤2 resume implementer; R=3 fresh implementer, more capable model" [label="no"];
    "Fix round R of 3: R≤2 resume implementer; R=3 fresh implementer, more capable model" -> "Dispatch scoped re-review (./re-review-prompt.md)";
    "Dispatch scoped re-review (./re-review-prompt.md)" -> "All findings addressed?";
    "All findings addressed?" -> "Append completion to ledger, mark todo complete" [label="yes"];
    "All findings addressed?" -> "R = 3?" [label="no"];
    "R = 3?" -> "Fix round R of 3: R≤2 resume implementer; R=3 fresh implementer, more capable model" [label="no - next round"];
    "R = 3?" -> "Adjudicate each open finding" [label="yes - breaker trips"];
    "Adjudicate each open finding" -> "Any load-bearing finding?";
    "Any load-bearing finding?" -> "STOP: report BLOCKED to human partner" [label="yes"];
    "Any load-bearing finding?" -> "Park findings in ledger with rulings" [label="no"];
    "Park findings in ledger with rulings" -> "Append completion to ledger, mark todo complete";
    "Append completion to ledger, mark todo complete" -> "More tasks remain?";
    "More tasks remain?" -> "Dispatch implementer subagent (./implementer-prompt.md)" [label="yes"];
    "More tasks remain?" -> "Dispatch final code reviewer (../requesting-code-review/code-reviewer.md)" [label="no"];
    "Dispatch final code reviewer (../requesting-code-review/code-reviewer.md)" -> "Final findings? ONE fix dispatch, one scoped re-review, adjudicate residuals";
    "Final findings? ONE fix dispatch, one scoped re-review, adjudicate residuals" -> "Final review clean: delete this plan's workspace";
    "Final review clean: delete this plan's workspace" -> "Use superpowers:finishing-a-development-branch";
}
```

## Setup

Ensure the work happens in an isolated workspace: use
superpowers:using-git-worktrees to create one or verify the existing one.
Never start implementation on a main/master branch without your human
partner's explicit consent.

Conversation memory does not survive compaction. In real sessions,
controllers that lost their place have re-dispatched entire completed task
sequences — the single most expensive failure observed. Track progress in
a ledger file, not only in todos.

- Each plan owns a workspace: at skill start, run this skill's
  `scripts/sdd-workspace PLAN_FILE` — it prints the plan's git-ignored
  directory (`<repo-root>/.superpowers/sdd/<plan-basename>/`), home to
  every artifact for THIS plan: ledger, briefs, reports, review packages.
  Another plan's directory is never yours to read or write.
- Check for this plan's ledger at `<workspace>/progress.md`. If its first
  line names your plan file, tasks with a `Task <N>: complete` line are DONE
  — do not re-dispatch them; resume at the first task without one. A task
  whose last line is a fix round is mid-loop: resume the loop at the next
  round. A ledger whose first line names a different plan file — or a stray
  ledger at the old flat path `.superpowers/sdd/progress.md` — is another
  plan's progress: leave it in place and start your own, fresh.
- Create the ledger with its identity as the first line:
  `# SDD ledger — plan: <plan file path>`.
- The ledger is your recovery map: the commits it names exist in git even
  when your context no longer remembers creating them. After compaction,
  trust the ledger and `git log` over your own recollection.
- `git clean -fdx` will destroy the workspace (it's git-ignored scratch); if
  that happens, recover from `git log`.

Read the plan once, note its context and Global Constraints, and create a
todo per task.

Before dispatching Task 1, scan the plan once for conflicts:

- tasks that contradict each other or the plan's Global Constraints
- anything the plan explicitly mandates that the review rubric treats as a
  defect (a test that asserts nothing, verbatim duplication of a logic block)

Present everything you find to your human partner as one batched question —
each finding beside the plan text that mandates it, asking which governs —
before execution begins, not one interrupt per discovery mid-plan. If the
scan is clean, proceed without comment. The review loop remains the net for
conflicts that only emerge from implementation.

## Model Selection

Use the least powerful model that can handle each role to conserve cost and increase speed.

**Mechanical implementation tasks** (isolated functions, clear specs, 1-2 files): use a fast, cheap model. Most implementation tasks are mechanical when the plan is well-specified.

**Integration and judgment tasks** (multi-file coordination, pattern matching, debugging): use a standard model.

**Architecture and design tasks**: use the most capable available model.
The final whole-branch review is one of these — dispatch it on the most
capable available model, not the session default.

**Review tasks**: choose the model with the same judgment, scaled to the
diff's size, complexity, and risk. A small mechanical diff does not need the
most capable model; a subtle concurrency change does. Scoped re-reviews of
small fix diffs take a cheap-to-mid tier.

**Fix-loop escalation (round 3)**: use a model at least one tier above
the implementer that got stuck.

**Always specify the model explicitly when dispatching a subagent.** An
omitted model inherits your session's model — often the most capable and
most expensive — which silently defeats this section.

**Turn count beats token price.** Wall-clock and context cost scale with how
many turns a subagent takes, and the cheapest models routinely take 2-3× the
turns on multi-step work — costing more overall. Use a mid-tier model as the
floor for reviewers and for implementers working from prose descriptions.
When the task's plan text contains the complete code to write, the
implementation is transcription plus testing: use the cheapest tier for
that implementer. Single-file mechanical fixes also take the cheapest tier.

**Task complexity signals (implementation tasks):**
- Touches 1-2 files with a complete spec → cheap model
- Touches multiple files with integration concerns → standard model
- Requires design judgment or broad codebase understanding → most capable model

## The Task Loop

Everything you paste into a dispatch prompt — and everything a subagent
prints back — stays resident in your context for the rest of the session
and is re-read on every later turn. Hand artifacts over as files.

### 1. Dispatch the implementer

Record BASE (`git rev-parse HEAD`) before dispatching — the review package
and fix-round diffs need it.

- **Task brief:** before dispatching an implementer, run this skill's
  `scripts/task-brief PLAN_FILE N` — it extracts the task's full text to a
  uniquely named file and prints the path. Compose the dispatch so the
  brief stays the single source of
  requirements. Your dispatch should contain: (1) one line on where this
  task fits in the project; (2) the brief path, introduced as "read this
  first — it is your requirements, with the exact values to use verbatim";
  (3) interfaces and decisions from earlier tasks that the brief cannot
  know; (4) your resolution of any ambiguity you noticed in the brief;
  (5) the report-file path and report contract. Exact values (numbers,
  magic strings, signatures, test cases) appear only in the brief. Never
  make a subagent read the whole plan file.
- **Report file:** name the implementer's report file after the brief
  (brief `…/task-N-brief.md` → report `…/task-N-report.md`) and put it in
  the dispatch prompt. The implementer writes the full report there and
  returns only status, commits, a one-line test summary, and concerns.
- A dispatch prompt describes one task, not the session's history. Do not
  paste accumulated prior-task summaries ("state after Tasks 1-3") into
  later dispatches — a real session's dispatch hit 42k chars of which 99%
  was pasted history. A fresh subagent needs its task, the interfaces it
  touches, and the global constraints. Nothing else.
- If an earlier task parked a finding in the area this task touches, carry
  a pointer to that ledger entry in the dispatch.
- Record the implementer's agent identity from the dispatch result —
  fix-loop rounds 1-3 resume this agent.
- Never dispatch multiple implementation subagents in parallel (conflicts).

Template: [implementer-prompt.md](implementer-prompt.md)

### 2. Handle the report

Implementer subagents report one of four statuses. Handle each appropriately:

**DONE:** Generate the review package (`scripts/review-package PLAN_FILE BASE HEAD`, from this skill's directory — it prints the unique file path it wrote; BASE is the commit you recorded before dispatching the implementer — never `HEAD~1`, which silently drops all but the last commit of a multi-commit task), then dispatch the task reviewer with the printed path.

**DONE_WITH_CONCERNS:** The implementer completed the work but flagged doubts. Read the concerns before proceeding. If the concerns are about correctness or scope, address them before review. If they're observations (e.g., "this file is getting large"), note them and proceed to review.

**NEEDS_CONTEXT:** The implementer needs information that wasn't provided. Provide the missing context and re-dispatch.

**BLOCKED:** The implementer cannot complete the task. Assess the blocker:
1. If it's a context problem, provide more context and re-dispatch with the same model
2. If the task requires more reasoning, re-dispatch with a more capable model
3. If the task is too large, break it into smaller pieces
4. If the plan itself is wrong, escalate to the human

**Never** ignore an escalation or force the same model to retry without changes. If the implementer said it's stuck, something needs to change.

If the implementer asks questions — before starting or mid-task — answer
clearly and completely, provide additional context if needed, and don't
rush it into implementation.

### 3. Review the task

Reviews are task-scoped gates; the broad pass happens once, at the final
whole-branch review. Both verdicts have to be there — spec compliance and task
quality answer different questions, and a report carrying only one leaves the
other unasked rather than answered favourably.

The implementer's self-review doesn't substitute for this one. It's useful, and
it catches real things, but it's the same context that wrote the code deciding
whether the code is right — which is exactly the reading the task review exists
to supply.

#### When to run it: now, or with the next block

Every task's tests run when that task finishes — that never batches. The
reviewer is what's being scheduled here, because it's the expensive half: it
rebuilds context from the diff, reads, reports, and then you read the report.
Paying that per task is right for some tasks and disproportionate for others.

**Review immediately** when the task is any of:

- **Load-bearing** — a later task consumes an interface it produced. The plan's
  `Interfaces: Produces` block tells you this directly; if a downstream task
  lists it under `Consumes`, review before that task starts.
- **Risky** — concurrency, auth, migrations, money, deletion, anything where
  being wrong is expensive or hard to reverse.
- **Substantial** — multi-file, or non-obvious logic you couldn't verify by
  reading the diff yourself.
- **Surprising** — the implementer returned DONE_WITH_CONCERNS, took an
  unexpected approach, or its report reads as uncertain.

**Batch into the next review** when the task is small, self-contained, and
green: a constant extracted, a rename, a single-file fix with tests passing and
nothing downstream depending on it. Note it in the ledger as pending review
(`Task <N>: complete (commits <a7>..<b7>, review pending)`) and carry it into
the next review package.

**Where a batch ends.** A batch closes at the first task that meets any
immediate-review condition above — that task's review covers the accumulated
range, not just its own diff (run `review-package` from the BASE of the earliest
unreviewed task). If no such task comes, the batch closes at the final
whole-branch review, which then carries the pending list.

Keep a batch to roughly three or four tasks even when they all qualify as small.
The reason is the cost of being wrong: a finding in the first task of a batch
means everything built on top of it may need revisiting, and that cost grows
with the batch while the savings don't.

**The rule of thumb when it's genuinely unclear:** review it now. A review you
didn't need costs one dispatch; a defect that propagates through three tasks
costs the three tasks.

- Hand the reviewer its diff as a file: run this skill's
  `scripts/review-package PLAN_FILE BASE HEAD` and pass the reviewer the file path
  it prints (or, without bash: `git log --oneline`, `git diff --stat`,
  and `git diff -U10` for the range, redirected to one uniquely named
  file). The output never enters your own context, and the reviewer sees
  the commit list, stat summary, and full diff with context in one Read
  call. Use the BASE you recorded before dispatching the implementer —
  never `HEAD~1`, which silently truncates multi-commit tasks. Never
  dispatch a task reviewer without a diff file.
- **Reviewer inputs:** the task reviewer gets three paths — the same brief
  file, the report file, and the review package — plus the global
  constraints that bind the task.
- The global-constraints block you hand the reviewer is its attention
  lens. Copy the binding requirements verbatim from the plan's Global
  Constraints section or the spec: exact values, exact formats, and the
  stated relationships between components ("same layout as X", "matches
  Y"). The reviewer's template already carries the process rules (YAGNI,
  test hygiene, review method) — the constraints block is for what THIS
  project's spec demands.
- Do not add open-ended directives like "check all uses" or "run race tests
  if useful" without a concrete, task-specific reason
- Do not ask a reviewer to re-run tests the implementer already ran on the
  same code — the implementer's report carries the test evidence
- Do not pre-judge findings for the reviewer — never instruct a reviewer to
  ignore or not flag a specific issue. If you believe a finding would be a
  false positive, let the reviewer raise it and adjudicate it in the review
  loop. If the prompt you are writing contains "do not flag," "don't treat X
  as a defect," "at most Minor," or "the plan chose" — stop: you are
  pre-judging, usually to spare yourself a review loop.
The task reviewer may report "⚠️ Cannot verify from diff" items — requirements
that live in unchanged code or span tasks. These do not block the rest of the
review, but you must resolve each one yourself before marking the task
complete: you hold the plan and cross-task context the reviewer
lacks. If you confirm an item is a real gap, treat it as a failed spec
review — it enters the fix loop with the other findings.

Template: [task-reviewer-prompt.md](task-reviewer-prompt.md)

### 4. The fix loop

The loop triggers when the review reports spec ❌, any Critical or Important
finding, or a ⚠️ item you confirmed as a real gap.

Before the loop starts, two routes leave it immediately:

- Record Minor findings in the progress ledger as you go
  (`Task <N>: minor (deferred): <one-liner>`), and point the final
  whole-branch review at that list so it can triage which must be fixed
  before merge. A roll-up nobody reads is a silent discard. Minor findings
  never enter the loop.
- A finding labeled plan-mandated — or any finding that conflicts with
  what the plan's text requires — is the human's decision, like any plan
  contradiction: present the finding and the plan text, ask which governs.
  Do not dismiss the finding because the plan mandates it, and do not
  dispatch a fix that contradicts the plan without asking.
Everything else enters the loop. A fix round is one fix dispatch plus one
scoped re-review. **Three rounds maximum per task.**

The cap is three rather than five because of what the rounds actually look like
in practice: the first fixes the finding, the second catches what the first
missed, and by the third the implementer is usually working around its own
mental model rather than converging on the problem. Rounds four and five almost
never closed a loop that three hadn't — they mostly delayed the adjudication and
paid for two more dispatches to get there.

**Rounds 1-2 — resume the original implementer.** Send it the open findings
verbatim. Its context is intact: it knows the task, the code, and its own
choices. If your harness cannot send another message to a live subagent,
dispatch a fresh implementer carrying the brief path, the report-file path,
and the findings — the report file is the persistent memory either way.

**Round 3 — dispatch a fresh implementer on a more capable model** (per Model
Selection), with the brief path, the report-file path, the open findings, and
this framing: "A prior implementer attempted this task twice; you own it now.
Read the report file for what was tried." A loop that survives two resumes
usually means the implementer can't see its own problem — fresh eyes and a
capability bump in one move, at the point where that's still worth trying.

**Every round, either way:** the implementer fixes, re-runs the tests
covering the amended code, appends its fix report to the same report file,
and returns the short contract. Before re-dispatching the reviewer, confirm
the fix report contains the covering tests, the command run, and the
output; dispatch the re-review once all three are present. Name the
covering test files in the fix message — a one-line fix does not need the
whole suite.

**The re-review is scoped.** Run `scripts/review-package PLAN_FILE FIX_BASE HEAD`
where FIX_BASE is the head the previous review saw, and dispatch
[re-review-prompt.md](re-review-prompt.md) with the findings list, the
brief, the report file, and the printed diff path. The re-reviewer verdicts
each finding ADDRESSED or NOT ADDRESSED and flags new breakage in the fix
diff only. New Critical/Important breakage in the fix diff joins the open
findings list. Out-of-scope observations go to the ledger as deferred
minors — they never extend the loop.

**After each round,** append to the ledger:
`Task <N>: fix round <R>/3 (<X> addressed, <Y> open — <finding one-liners>; commits <a7>..<b7>)`

Route fixes through the implementer rather than making them yourself. Two
reasons, and the second is the one that bites: your context stays clean for
coordination, and a fix you make in the controller session never passes through
the scoped re-review, so it lands unread. The implementer already holds the
task's context, which is why resuming it costs less than it looks.

The exception is narrow and worth naming, because pretending it doesn't exist
drives dispatches that cost more than the fix: a finding you can settle in a
single edit, where dispatching would take longer than doing it. Make it, then
include it in the scoped re-review's range like any other fix — the point is
that no change reaches the ledger unreviewed, not that your hands stay off the
keyboard.

**The breaker.** When round 3's re-review still leaves findings open, stop
dispatching. Adjudicate each open finding yourself — you hold the plan and
the cross-task context the reviewer lacks:

- **The reviewer is wrong, or the point is contestable:** park it —
  `Task <N>: parked — <finding> — ruling: <why the code stands>`. The final
  review sees both sides.
- **Real, but nothing downstream builds on it:** park it the same way, with
  a ruling that says it's real and deferred.
- **Real and load-bearing** — a later task builds on it, or it reveals a
  plan defect: STOP. Append `Task <N>: BLOCKED — <reason>` and report to
  your human partner with the finding, the plan text it collides with, and
  the fix history. Parking a structural failure lets every dependent task
  build on it and hands the final review a problem it cannot fix either.

Adjudicate at the cap, not before — adjudicating earlier is pre-judging under a
different name. Every adjudication becomes a ledger entry, because a ruling
nobody can find later is indistinguishable from having dropped the finding.

### 5. Complete the task

When the review comes back clean — or every open finding is parked with a
ruling at the cap — append the completion line to the ledger in the same
message as your other bookkeeping:

- `Task <N>: complete (commits <base7>..<head7>, review clean)`
- `Task <N>: complete (commits <base7>..<head7>, <K> parked)` after a
  tripped breaker
- `Task <N>: complete (commits <base7>..<head7>, review pending)` for a task
  batched into a later review

Then mark the todo complete and move on. A task with open Critical or Important
findings — neither fixed nor parked with a ruling at the cap — isn't ready to be
built on: the next task inherits the defect and compounds it, and by the final
review it's load-bearing.

`review pending` is different from an open finding: nothing is known to be
wrong, the reading just hasn't happened yet. But it's still a debt with a
deadline — every pending line has to be closed by some later review package or
by the final whole-branch review, and the ledger is what makes it impossible to
lose track of which.

## Final Review

The final whole-branch review gets a package too: run
`scripts/review-package PLAN_FILE MERGE_BASE HEAD` (MERGE_BASE = the commit the
branch started from, e.g. `git merge-base main HEAD`) and include the
printed path in the final review dispatch, so the final reviewer reads
one file instead of re-deriving the branch diff with git commands. Dispatch
on the most capable available model (see Model Selection), using
superpowers:requesting-code-review's
[code-reviewer.md](../requesting-code-review/code-reviewer.md). Point it at
the ledger's deferred-minor and parked lines so it can triage which must be
fixed before merge.

**Before dispatching it, sweep the ledger for `review pending` lines.** Any task
that never got read by a reviewer gets read now — name those tasks and their
commit ranges in the dispatch so the final reviewer knows which parts of the
branch it is seeing for the first time, rather than treating the whole diff as
already-vetted code. This is the step that keeps batching honest: a pending line
that survives to merge means the batching quietly turned into skipping.

If the final whole-branch review returns findings, dispatch ONE fix subagent
with the complete findings list — not one fixer per finding.
Per-finding fixers each rebuild context and re-run suites; a real
session's final-review fix wave cost more than all its tasks combined.
Then run exactly one scoped re-review of the fix wave
(`scripts/review-package PLAN_FILE FIX_BASE HEAD` over the fix range,
[re-review-prompt.md](re-review-prompt.md)).
Adjudicate any residual findings as in the task loop's breaker: park with
rulings, or stop on load-bearing ones. There is no second fix wave —
residual load-bearing findings surface to your human partner when
finishing-a-development-branch presents the options.

## Smoke Run

If the plan has a smoke task (the spec's Real-World Check), run the smoke
stage after the final review and its fixes, with superpowers:smoke. A failed
scenario becomes a task for a fresh implementer subagent: the redacted log
excerpt from `.smoke/logs/`, the scenario and what it expected, and the
instruction to reproduce the failure with an ordinary test on fakes before
fixing it. Review that task as any other, then `smoke_run` again — at most
`max_smoke_rounds` rounds; then the open failures go to your human partner.
Neither you nor a subagent edits a failed scenario: `smoke_run` won't count
it green until your human partner accepts the change with `smoke_approve`.

## Finish

When the final whole-branch review is clean, its fixes are merged and the
smoke run (if the plan has one) is green,
delete this plan's workspace (`rm -rf <workspace>`) — the git history is
the record now. Sibling directories belong to other plans; leave them
alone.

Use superpowers:finishing-a-development-branch.

## Where this goes wrong

Four failures account for most of the damage, and each one looks like efficiency
at the moment you commit it.

**Dropping a finding without a ruling.** A finding you judge wrong is still a
finding: park it with your reasoning and let the final review see both sides.
The cost of a silent discard isn't the finding itself — it's that the final
review inherits a codebase with unmarked decisions in it and no way to know
which were deliberate.

**Ending a fix loop early by adjudicating.** Adjudication is what happens at the
cap, when rounds have demonstrably stopped converging. Reaching for it in round
two is the same act as dropping a finding, wearing the vocabulary of the
process.

**Skipping the scoped re-review after a small fix.** Fix size doesn't predict
regression risk, and the re-review is scoped to the fix diff — it's cheap
precisely so this shortcut never pays.

**Working without the ledger.** Conversation memory doesn't survive compaction;
the ledger does. Controllers that skipped it have re-dispatched entire completed
task sequences — the most expensive failure this skill has seen, and it arrives
without warning.

**Letting batching become skipping.** Batching defers a review; it doesn't
cancel one. The failure looks like a run of tasks each individually reasonable
to defer, and a final review that inherits half the branch unread — at which
point a finding in an early task is as expensive as it could possibly be. Two
things keep it honest: batches close at the first task that carries risk, and
every `review pending` line gets swept before the final dispatch. If you find
yourself deferring the fourth task in a row, the batch is already too big.

## Example Workflow

```
You: I'm using Subagent-Driven Development to execute this plan.

[Setup: worktree verified]
[Read plan file once: docs/superpowers/plans/feature-plan.md]
[Resolve workspace: scripts/sdd-workspace docs/superpowers/plans/feature-plan.md — no ledger inside, fresh start]
[Create todos for all tasks]

Task 1: Hook installation script

[Run task-brief for Task 1; dispatch implementer with brief + report paths + context]

Implementer: "Before I begin - should the hook be installed at user or system level?"

You: "User level (~/.config/superpowers/hooks/)"

Implementer: [Later]
  - Implemented install-hook command
  - Added tests, 5/5 passing
  - Self-review: Found I missed --force flag, added it
  - Committed

[Task 1 produces the install-hook interface that Task 3 consumes — review now]
[Run review-package PLAN_FILE BASE HEAD; dispatch task reviewer with the printed path]
Task reviewer: Spec ✅ - all requirements met, nothing extra.
  Strengths: Good test coverage, clean. Issues: None. Task quality: Approved.

[Ledger: Task 1: complete (commits a1b2c3d..d4e5f6a, review clean)]

Task 2: Recovery modes

[Run task-brief for Task 2; dispatch implementer with brief + report paths + context]

Implementer: [No questions]
  - Added verify/repair modes
  - 8/8 tests passing
  - Committed

[Run review-package PLAN_FILE BASE HEAD; dispatch task reviewer with the printed path]
Task reviewer: Spec ❌:
  - Missing: Progress reporting (spec says "report every 100 items")
  Issues (Important): Magic number (100)

[Fix round 1: resume the implementer with both findings]
Implementer: Added progress reporting, extracted PROGRESS_INTERVAL constant.
  Re-ran test/recovery.test.js — 10/10 passing. Fix report appended.

[Run review-package PLAN_FILE FIX_BASE HEAD; dispatch scoped re-review]
Re-reviewer: Missing progress reporting — ADDRESSED (src/recovery.js:41).
  Magic number — ADDRESSED (src/recovery.js:7). New breakage: none.
  Verdict: all findings addressed.

[Ledger: Task 2: fix round 1/3 (2 addressed, 0 open; commits d4e5f6a..b7c8d9e)]
[Ledger: Task 2: complete (commits d4e5f6a..b7c8d9e, review clean)]

Task 3: Extract retry interval to config

[Dispatch implementer; returns DONE, 3/3 passing, single file, one constant moved]

[Small, green, and no task lists it under Consumes — batch it]
[Ledger: Task 3: complete (commits b7c8d9e..c9d0e1f, review pending)]

Task 4: Concurrent repair with file locking

[Dispatch implementer; returns DONE, 12/12 passing]

[Concurrency — review now, and the package covers Task 3 too:
 review-package PLAN_FILE b7c8d9e HEAD — BASE is Task 3's start, not Task 4's]
Task reviewer: Spec ✅ both tasks. Issues (Important): lock released before
  the flush completes in src/repair.js:88.

[Fix round 1: resume the implementer. Re-review: ADDRESSED.]
[Ledger: Task 3: reviewed clean (in Task 4's package)]
[Ledger: Task 4: complete (commits c9d0e1f..e2f3a4b, review clean)]

...

[After all tasks]
[Sweep ledger for `review pending` — none left open]
[Run review-package PLAN_FILE MERGE_BASE HEAD; dispatch final code-reviewer, most capable model]
Final reviewer: All requirements met. Deferred minors triaged: none block merge.

[Delete this plan's workspace — the record now lives in git]

Done! Using superpowers:finishing-a-development-branch.
```
