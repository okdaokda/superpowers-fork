---
name: smoke
description: Use when a plan's implementation is finished and its spec has a "Real-World Check" section — before finishing the branch or closing the TDD pipeline — and when a project needs smoke scenarios set up against a real bot, API or database instead of fakes.
---

# Smoke

## Overview

Unit and integration tests run on fakes: a fake Telegram, a test database,
stubs for every outside service. Whatever lives at the seam with the real
world — the actual Bot API, a real user account talking to the bot, migrations
on a real Postgres, the app started as a whole — they never touch. The smoke
stage does: it starts the real app against staging and runs the user's
scenarios end to end.

It works the same in all three execution modes; only what happens with a
failure differs (below). Commands live in `scripts/bin/` in this skill's base
directory; run them from the project root.

**Announce at start:** "I'm using the smoke skill to check the app against the real environment."

## Files in the Project

| File | In git | What |
|---|---|---|
| `smoke.yaml` | yes | settings; `smoke.example.yaml` in this directory documents every key |
| `.env.smoke.example` | yes | names of the variables the scenarios need |
| `.env.smoke` | **no** | the values — tokens, sessions, staging URLs. Filled in by your human partner |
| `tests/smoke/` | yes | scenarios; its `conftest.py` keeps them out of every run without `TDD_SMOKE=1` |
| `.smoke.lock` | yes | hashes of the scenarios, `smoke.yaml`, `.env.smoke.example` |
| `.smoke/` | no | `report.json` and `logs/round-N/` — everything already redacted |

## Setting Up (the plan's smoke task)

writing-plans puts this task before any implementation when the spec has a
Real-World Check section:

1. `smoke_init` — template config, example env file, the conftest guard,
   `.gitignore` lines, deny rules so no session reads the secrets.
2. Fill in `smoke.yaml`: `app_cmd` (the app in the foreground; the run
   backgrounds it), `setup_cmd` (database up, migrations), `ready_check`
   (a line the app logs when ready, or a command that exits 0), `checks`,
   and `allowed_hosts` — staging only.
3. List the variable names in `.env.smoke.example`. Ask your human partner
   to create `.env.smoke` with the values; never write values yourself.
4. One scenario per file under `tests/smoke/`, from the spec's scenarios,
   through real clients: a Telethon/Pyrogram client logged in as a second
   account sends `/start` and waits for the reply; an HTTP client hits the
   staging URL. Secrets come from `os.environ`, never from the file.
5. `smoke_lock` — hashes and commits. From here the scenarios are fixed.

**Telegram bot on webhooks:** for the smoke run it starts in polling mode
(an env switch read by the app), or `app_cmd` opens a tunnel first and sets
the webhook to it. A bot already on polling needs nothing.

**Logging a user client in** (Telethon/Pyrogram session): the login asks for
a code from Telegram. Write a small login script and ask your human partner
to run it in a separate terminal window — not through `!` in this session,
where the code would land in the conversation. The session file is
gitignored and closed to reading.

## Running

```bash
<this skill>/scripts/bin/smoke_run
```

It checks the scenarios against `.smoke.lock`, runs `smoke_preflight`, sets
up, starts the app, waits until ready, runs the scenarios with the env
values, reruns failed ones `smoke_retries` times, and always stops the app
and tears down.

| Exit | Meaning | Next |
|---|---|---|
| 0 | every scenario passed | finish (below) |
| 1 | a scenario failed, or none ran | a fix round (below) |
| 2 | preflight refused, setup failed, or the app didn't come up | fix what it names; usually the environment, often your human partner's part |
| 4 | the scenarios differ from the lock | not counted green — see below |

A scenario marked `flaky` passed only on a rerun. It counts as passed, but
mention it: flakiness against a real service often means a missing wait or a
race the users will hit too.

## Failures

Read the round's redacted logs (`.smoke/logs/round-N/run.log`, `app.log`).
For each failed scenario, find the cause in the app and **reproduce it first
with an ordinary test on fakes** — the smoke run is too slow and too costly
to be the test that drives the fix, and the reproduction keeps the bug from
returning unnoticed. Then the fix goes through the mode you're in:

- **subagent-driven-development** — each failure becomes a new task for an
  implementer subagent: the redacted log excerpt, the scenario's name and
  what it expected, and the instruction to write the reproducing test first.
  Review it like any task, then `smoke_run` again.
- **executing-plans** — you fix it yourself, by the same rule: reproducing
  test, fix, the suite, then `smoke_run` again.
- **TDD pipeline** — each failure becomes a fix task with `"fix": true`,
  `"smoke": "<scenario id>"` and the reproducing test as its `tests`, in one
  new last wave; then `lock_fix_tasks --smoke <plan.json>`, `orchestrate`,
  `final_verify`, `smoke_run`. superpowers:orchestrate has the details.

`smoke_run` counts failed rounds per lock and says when `max_smoke_rounds`
is used up. Then stop and give your human partner every failure still open,
with the logs.

Two kinds of failure are not fix rounds; they go to your human partner at
once: one you can't reproduce on fakes (it lives in the environment — a
wrong staging config, a rate limit, an account restriction), and a scenario
that is itself wrong.

## Changed Scenarios

A failed scenario is not fixed by editing it. Whatever made it fail is still
in the app, and a scenario adjusted to the app no longer checks what the user
was promised. That's why the lock exists: a run on scenarios that differ from
`.smoke.lock` prints the diff and is never counted green (exit 4). If a
scenario really is wrong, show your human partner the diff and why; only they
can accept it, with `smoke_approve` in their terminal. In the TDD pipeline the
scenarios are also under the test lock, so the same change needs `unlock_tests`.

## Secrets

`.env.smoke` values reach only the processes `smoke_run` and
`smoke_preflight` start. Everything the stage writes or prints is redacted
(`«SMOKE:NAME»`), including URL-encoded forms and URL passwords. Keep it
that way: don't read `.env.smoke` or session files (deny rules close them
to Read; a shell `cat` would still work, so it's on you), don't put values
into scenarios (`smoke_lock` refuses), prompts, commits or reports, and
quote only the redacted logs. A value that leaked is revoked, not deleted.

## Finish

Green and counted (exit 0): report the scenarios and any flaky ones to your
human partner, then go on — superpowers:finishing-a-development-branch, or in
the pipeline `hack_scan` and the review. `close_pipeline` refuses until the
last smoke run is green, counted and made on main as it is now; your human
partner can skip it with `close_pipeline --skip-smoke` in their terminal.
