# Superpowers

Superpowers is a complete software development methodology for your coding agents, built on top of a set of composable skills and some initial instructions that make sure your agent uses them.


## We're Hiring!

We're hiring someone to help out full time with Superpowers community and code work. 
You can read about the job at https://primeradiant.com/jobs/superpowers-community-engineer/
If this sounds like someone you know, definitely send them our way.

## Quickstart

Give your agent Superpowers: [Claude Code](#claude-code), [Antigravity](#antigravity), [Codex App](#codex-app), [Codex CLI](#codex-cli), [Cursor](#cursor), [Factory Droid](#factory-droid), [Gemini CLI](#gemini-cli), [GitHub Copilot CLI](#github-copilot-cli), [Kimi Code](#kimi-code), [OpenCode](#opencode), [Pi](#pi).

## How it works

It starts from the moment you fire up your coding agent. As soon as it sees that you're building something, it *doesn't* just jump into trying to write code. Instead, it steps back and asks you what you're really trying to do. 

Once it's teased a spec out of the conversation, it shows it to you in chunks short enough to actually read and digest. 

After you've signed off on the design, your agent puts together an implementation plan that's clear enough for an enthusiastic junior engineer with poor taste, no judgement, no project context, and an aversion to testing to follow. It emphasizes true red/green TDD, YAGNI (You Aren't Gonna Need It), and DRY. 

Next up, once you say "go", it launches a *subagent-driven-development* process, having agents work through each engineering task, inspecting and reviewing their work, and continuing forward. It's not uncommon for your agent to work autonomously for a couple hours at a time without deviating from the plan you put together.

There's a bunch more to it, but that's the core of the system. And because the skills trigger automatically, you don't need to do anything special. Your coding agent just has Superpowers.

## Commercial Services

If you're using Superpowers in enterprise and could benefit from commercial support, additional tooling, or managed spending, please don't hesitate to drop us a line at sales@primeradiant.com.

## Installation

Installation differs by harness. If you use more than one, install Superpowers separately for each one.

### Claude Code

Superpowers is available via the [official Claude plugin marketplace](https://claude.com/plugins/superpowers)

#### Official Marketplace

- Install the plugin from Anthropic's official marketplace:

  ```bash
  /plugin install superpowers@claude-plugins-official
  ```

#### Superpowers Marketplace

The Superpowers marketplace provides Superpowers and some other related plugins for Claude Code.

- Register the marketplace:

  ```bash
  /plugin marketplace add obra/superpowers-marketplace
  ```

- Install the plugin from this marketplace:

  ```bash
  /plugin install superpowers@superpowers-marketplace
  ```

### Antigravity

Install Superpowers as a plugin from this repository:

```bash
agy plugin install https://github.com/obra/superpowers
```

Antigravity runs the plugin's session-start hook, so Superpowers is active from
the first message. Reinstall with the same command to update.

### Codex App

Superpowers is available via the [official Codex plugin marketplace](https://github.com/openai/plugins).

- In the Codex app, click on Plugins in the sidebar.
- You should see `Superpowers` in the Coding section.
- Click the `+` next to Superpowers and follow the prompts.

### Codex CLI

Superpowers is available via the [official Codex plugin marketplace](https://github.com/openai/plugins).

- Open the plugin search interface:

  ```bash
  /plugins
  ```

- Search for Superpowers:

  ```bash
  superpowers
  ```

- Select `Install Plugin`.

### Cursor

- In Cursor Agent chat, install from marketplace:

  ```text
  /add-plugin superpowers
  ```

- Or search for "superpowers" in the plugin marketplace.

### Factory Droid

- Register the marketplace:

  ```bash
  droid plugin marketplace add https://github.com/obra/superpowers
  ```

- Install the plugin:

  ```bash
  droid plugin install superpowers@superpowers
  ```

### Gemini CLI

- Install the extension:

  ```bash
  gemini extensions install https://github.com/obra/superpowers
  ```

- Update later:

  ```bash
  gemini extensions update superpowers
  ```

### GitHub Copilot CLI

- Register the marketplace:

  ```bash
  copilot plugin marketplace add obra/superpowers-marketplace
  ```

- Install the plugin:

  ```bash
  copilot plugin install superpowers@superpowers-marketplace
  ```

### Kimi Code

Superpowers is available in Kimi Code's plugin marketplace.

- Open Kimi Code's plugin manager:

  ```text
  /plugins
  ```

- Go to `Marketplace` > `Superpowers` and install it.

- Or install directly from this repository:

  ```text
  /plugins install https://github.com/obra/superpowers
  ```

- Detailed docs: [docs/README.kimi.md](docs/README.kimi.md)

### OpenCode

OpenCode uses its own plugin install; install Superpowers separately even if you
already use it in another harness.

- Tell OpenCode:

  ```
  Fetch and follow instructions from https://raw.githubusercontent.com/obra/superpowers/refs/heads/main/.opencode/INSTALL.md
  ```

- Detailed docs: [docs/README.opencode.md](docs/README.opencode.md)

### Pi

Install Superpowers as a Pi package from this repository:

```bash
pi install git:github.com/obra/superpowers
```

For local development, run Pi with this checkout loaded as a temporary package:

```bash
pi -e /path/to/superpowers
```

The Pi package loads the Superpowers skills and a small extension that injects the `using-superpowers` bootstrap at session startup and again after compaction. Pi has native skills, so no compatibility `Skill` tool is required. Subagent and task-list tools remain optional Pi companion packages.

## The Basic Workflow

1. **brainstorming** - Activates before writing code. Refines rough ideas through questions, explores alternatives, presents design in sections for validation. Saves design document.

2. **using-git-worktrees** - Activates after design approval. Creates isolated workspace on new branch, runs project setup, verifies clean test baseline.

3. **writing-plans** - Activates with approved design. Breaks work into bite-sized tasks (2-5 minutes each). Every task has exact file paths, complete code, verification steps.

4. **subagent-driven-development** or **executing-plans** - Activates with plan. Dispatches fresh subagent per task with two-stage review (spec compliance, then code quality), or executes in batches with human checkpoints.

5. **test-driven-development** - Activates during implementation. Enforces RED-GREEN-REFACTOR: write failing test, watch it fail, write minimal code, watch it pass, commit. Deletes code written before tests.

6. **requesting-code-review** - Activates between tasks. Reviews against plan, reports issues by severity. Critical issues block progress.

7. **finishing-a-development-branch** - Activates when tasks complete. Verifies tests, presents options (merge/PR/keep/discard), cleans up worktree.

**The agent checks for relevant skills before any task.** Mandatory workflows, not suggestions.

## TDD Pipeline (this fork)

A third way to execute a plan, after **writing-plans**: the strongest model
writes and locks every test up front, then cheap workers implement the plan
wave by wave in parallel git worktrees, and branches merge one at a time
behind checks a script decides by exit code.

```
writing-plans ─► plan.md + plan.json (tasks: id, desc, tests, files, wave)
write-tests   ─► reads .pipeline/test-lessons.md · wave 0 written whole ·
                 tests + stubs for waves 1+ · verify_red · [draft_check: tests
                 pass on a draft written without them, if on] · lock_tests
                 → commit tagged tests-locked
orchestrate   ─► per wave: worktree task/<id> → claude -p (sonnet) until the
                 task's tests pass → escalate to opus → merge one by one:
                 lock pin · check_lock · scope · merge --no-ff · regression
                 · stuck on a blamed test → independent draft → test fixer
                 (opus) → script checks → relock → task again
finish        ─► final_verify · [smoke_run, if smoke.yaml: failures as "fix"
                 tasks via lock_fix_tasks --smoke] · hack_scan · hack review
                 on the strongest model · LIKELY findings as "fix" tasks via
                 lock_fix_tasks (≤ 2 rounds) · close_pipeline → tests-archive/<plan>
```

### Connecting a new project

Needs: a git repository with a `main` branch, `python3` ≥ 3.11 with PyYAML
(or `uv`, which supplies PyYAML per run without installing anything), pytest
in the project's environment, and the `claude` CLI logged in.

1. Brainstorm and plan as usual. writing-plans writes `<plan>.plan.json`
   next to the plan and checks it with `plan_check`; pick **TDD pipeline**
   when it asks how to execute.
2. **write-tests** runs `pipeline_init` the first time. It creates
   `pipeline.yaml` (commented; the full example is
   `skills/orchestrate/pipeline.example.yaml`), copies the guard hook to
   `.pipeline/bin/guard_hook`, adds it and deny rules for the lock tag to
   `.claude/settings.json`, adds ignores, and commits the hook, settings and
   `.gitignore`. **Review `pipeline.yaml` before the lock** — at least:
   - `test_cmd` — must be a pytest invocation with `{tests}`;
     `{root}/.venv/bin/python -m pytest -q {tests}` uses the main checkout's
     virtualenv from every worktree;
   - `setup_cmd` — anything a fresh worktree needs before tests run;
   - `env` — per-task ports and database URLs (`{port}`, `{id}`) if tests
     start servers or touch a database.
3. write-tests then writes wave 0 and the tests (after reading
   `.pipeline/test-lessons.md`), runs `verify_red` until it passes,
   and — when `draft_check: true` (off by default; worth it for tests with a
   database, sessions or shared state) — `draft_check` until it passes:
   Sonnet implements each task from the spec in a copy of the project
   without tests and without `.git`, and the tests must pass on it. Then
   `lock_tests`. From here the tests,
   `pipeline.yaml`, the plan and the hook are locked; they change only
   through the pipeline's own relocks (below) or `unlock_tests`, run by a
   person in a terminal.
4. **orchestrate** runs in the background and writes `.pipeline/report.json`
   (status, iterations, tokens, cost per task) and `.pipeline/logs/<id>/`.
   A rerun resumes: merged tasks are skipped. A task stuck on a test the
   strong model blames is checked on an independent draft; if the draft
   fails too, a test fixer may repair the test, the script checks the repair
   (test files only, still red on the stub, no other test broken, no test
   removed), relocks — the old lock kept as `tests-superseded/<sha>` — and
   reruns the task. At most `max_test_fixes` rounds per task.
5. On exit 0: `final_verify`, `hack_scan`, and the hack review, which also
   reviews every test repair.
6. Fixes after the review go through the pipeline too: a failing test per
   LIKELY finding, `"fix": true` tasks in a new last wave, `draft_check` if on,
   `lock_fix_tasks` (no unlock: it only accepts additions), orchestrate. At
   most `max_fix_rounds` rounds. While the pipeline is open, `final_verify`
   fails on any code commit to main that isn't a recorded task merge —
   docs-only commits (`non_code_files`) and commits a person accepts with
   `approve_commit` excepted.
7. `close_pipeline`: final_verify once more, then the lock is archived as
   `tests-archive/<plan>` and `tests-locked` removed. The next feature locks
   afresh.

### Smoke stage (all execution modes)

Tests run on fakes; the **smoke** skill checks the seam with the real world.
brainstorming asks for a *Real-World Check* section in the spec — the app's
real interfaces, end-to-end user scenarios, and what the person provides
(a test bot, a Telethon/Pyrogram session of a second account, a staging
database, sandbox keys). writing-plans makes the smoke scenarios Task 1, before
any code, and ends the plan with a smoke run — in subagent-driven,
executing-plans and the pipeline alike.

```
smoke_init       smoke.yaml, .env.smoke.example, tests/smoke/conftest.py (scenarios
                 run only with TDD_SMOKE=1), .gitignore, deny rules for the secrets
smoke_lock       hashes the scenarios, smoke.yaml and the example into .smoke.lock
smoke_preflight  every variable set; addresses within allowed_hosts; no value equal
                 to production .env; bot getMe, database port, custom checks
smoke_run        preflight → setup → app in the background → ready_check →
                 scenarios (failed ones rerun smoke_retries times, flaky marked)
                 → app stopped, teardown. 0 green · 1 failed · 2 refused · 4 changed
smoke_approve    a person at a terminal accepts changed scenarios
```

Failures go back as fixes, each reproduced first by an ordinary test on fakes:
a task for an implementer subagent (SDD), the agent itself (executing-plans), or
a fix task via `lock_fix_tasks --smoke` (pipeline) — at most `max_smoke_rounds`
rounds, then to the person. Secrets live only in the gitignored `.env.smoke`;
everything the stage writes or prints is redacted (`«SMOKE:NAME»`).

All commands are in `skills/orchestrate/scripts/bin/` and run from the
project root:

| Command | Does | Exit |
|---|---|---|
| `plan_check PLAN` | validate plan.json: overlaps in a wave, tests as files, shared files outside wave 0 | 0 / 1 |
| `pipeline_init` | prepare the project (see step 2) | 0 / 2 |
| `verify_red PLAN` | wave 0 green, every later test red from a stub | 0 / 1 |
| `draft_check PLAN [--rerun] \| --clean` | tests pass on a draft written from the spec without them | 0 / 1 |
| `lock_tests PLAN` | verify_red (and a passed draft_check, if on), then hash, commit, tag `tests-locked` | 0 / 1 |
| `lock_fix_tasks PLAN` | after the final step: add fix tasks and relock, no terminal needed | 0 / 1 / 3 |
| `check_lock [--ref R]` | R against the tag: modified / added / deleted tests | 0 / 1 / 3 |
| `orchestrate` | run the waves | 0 done, 1 stopped, 2 preflight, 3 paused |
| `final_verify` | check_lock on main, no code commits past the pipeline, full suite, no worktrees | 0 / 1 / 3 closed |
| `approve_commit SHA` | a person accepts one commit made outside the pipeline — interactive terminal only | 0 / 1 |
| `close_pipeline` | final_verify, then archive the lock to `tests-archive/<plan>` | 0 / 1 / 3 |
| `hack_scan` | leads for the hack review | 0 |
| `unlock_tests` | remove the lock — interactive terminal only | 0 / 1 |

**What protects the tests, and how far.** Workers run with `TDD_PIPELINE_WORKER=1`,
no plugins, and only Read/Edit/Write plus the test command; the guard hook
blocks their edits to tests, protected and shared files and anything outside
their worktree. Every branch is checked against the tag before merging
(`check_lock` reads the manifest from the tag, never from the branch), the
tag is pinned at the start of a run, and the plan's hash is in the lock. The
deny rules on `git tag -d tests-locked` and the terminal check in
`unlock_tests` stop the obvious commands from the main session, not a
determined one — the pinned tag and `check_lock` are what catch that.
The pipeline's own relocks (a repaired test, fix tasks) move the tag from
the scripts, and the orchestrator re-pins it; any other move still aborts
the run. Sessions can't read the main checkout's `.pipeline/logs`, where
the independent drafts are kept.

Tests for the pipeline itself: `tests/claude-code/test-tdd-pipeline-scripts.sh`
(no LLM; a scripted fake worker), `test-tdd-guard-live.sh` and
`test-tdd-testfix-live.sh` (real `claude -p`; part of `--integration`).

## What's Inside

### Skills Library

**Testing**
- **test-driven-development** - RED-GREEN-REFACTOR cycle (includes testing anti-patterns reference)

**Debugging**
- **systematic-debugging** - 4-phase root cause process (includes root-cause-tracing, defense-in-depth, condition-based-waiting techniques)
- **verification-before-completion** - Ensure it's actually fixed

**Collaboration** 
- **brainstorming** - Socratic design refinement
- **writing-plans** - Detailed implementation plans
- **executing-plans** - Batch execution with checkpoints
- **dispatching-parallel-agents** - Concurrent subagent workflows
- **requesting-code-review** - Pre-review checklist
- **receiving-code-review** - Responding to feedback
- **using-git-worktrees** - Parallel development branches
- **finishing-a-development-branch** - Merge/PR decision workflow
- **subagent-driven-development** - Fast iteration with two-stage review (spec compliance, then code quality)

**TDD pipeline (this fork)**
- **write-tests** - Wave 0 in full, tests and stubs for the rest, proven red, locked
- **orchestrate** - Workers in worktrees until tests pass, merged behind lock, scope and regression checks
- **smoke** - The real app against staging: user scenarios end to end, locked, secrets redacted (any execution mode)

**Meta**
- **writing-skills** - Create new skills following best practices (includes testing methodology)
- **using-superpowers** - Introduction to the skills system

## Philosophy

- **Test-Driven Development** - Write tests first, always
- **Systematic over ad-hoc** - Process over guessing
- **Complexity reduction** - Simplicity as primary goal
- **Evidence over claims** - Verify before declaring success

Read [the original release announcement](https://blog.fsck.com/2025/10/09/superpowers/).

## Contributing

The general contribution process for Superpowers is below. Keep in mind that we don't generally accept contributions of new skills and that any updates to skills must work across all of the coding agents we support.

1. Fork the repository
2. Switch to the 'dev' branch
3. Create a branch for your work
4. Follow the `writing-skills` skill for creating and testing new and modified skills
5. Submit a PR, being sure to fill in the pull request template.

Skill-behavior tests use the drill eval harness from [superpowers-evals](https://github.com/prime-radiant-inc/superpowers-evals/), cloned into `evals/` — see `evals/README.md` for setup. Plugin-infrastructure tests live at `tests/` and run via the relevant `run-*.sh` or `npm test`.

See `skills/writing-skills/SKILL.md` for the complete guide.

## Updating

Superpowers updates are somewhat coding-agent dependent, but are often automatic.

## License

MIT License - see LICENSE file for details

## Visual companion telemetry

Because skills and plugins don't provide any feedback to creators, we have no idea how many of you are using Superpowers. By default, the Prime Radiant logo on brainstorming's optional visual companion feature is loaded from our website. It includes the version of Superpowers in use. It does not include any details about your project, prompt, or coding agent. We don't see your clicks or anything about what you're building. This helps us have a rough idea of how many folks are using Superpowers and which version of Superpowers they're using. It's 100% optional. To disable this, set the environment variable `SUPERPOWERS_DISABLE_TELEMETRY` to any true value. Superpowers also honors Claude Code's `DISABLE_TELEMETRY` and `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` opt-outs.

## Community

Superpowers is built by [Jesse Vincent](https://blog.fsck.com) and the rest of the folks at [Prime Radiant](https://primeradiant.com).

- **Discord**: [Join us](https://discord.gg/35wsABTejz) for community support, questions, and sharing what you're building with Superpowers
- **Issues**: https://github.com/obra/superpowers/issues
- **Release announcements**: [Sign up](https://primeradiant.com/superpowers/) to get notified about new versions
